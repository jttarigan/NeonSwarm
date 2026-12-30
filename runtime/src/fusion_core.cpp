// fusion_core.cpp — manifest loader + fp32 reference executor for the frame interpolator's NPU part.
// The manifest is nested JSON, so this file carries a small reader of its own (the core's config parser only
// handles flat objects on purpose).
#include "neonrt/fusion_core.h"
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <utility>

namespace neonrt {

namespace {

struct JValue {
    enum Type { Null, Bool, Num, Str, Arr, Obj } type = Null;
    bool b = false; double n = 0; std::string s;
    std::vector<JValue> a; std::vector<std::pair<std::string, JValue>> o;
    const JValue* get(const char* key) const {
        if (type != Obj) return nullptr;
        for (auto& kv : o) if (kv.first == key) return &kv.second;
        return nullptr;
    }
    double num(const char* key, double def) const { const JValue* v = get(key); return v && v->type == Num ? v->n : def; }
    bool flag(const char* key, bool def) const { const JValue* v = get(key); return v && v->type == Bool ? v->b : def; }
    std::string str(const char* key) const { const JValue* v = get(key); return v && v->type == Str ? v->s : std::string(); }
};

struct JReader {
    const char* p; const char* end; std::string err;
    void ws() { while (p < end && (*p == ' ' || *p == '\n' || *p == '\r' || *p == '\t')) ++p; }
    bool fail(const char* m) { if (err.empty()) err = m; return false; }
    bool lit(const char* w) { size_t n = std::strlen(w); if (size_t(end - p) < n || std::strncmp(p, w, n)) return false; p += n; return true; }
    bool str(std::string& out) {
        if (p >= end || *p != '"') return fail("expected string");
        ++p;
        while (p < end && *p != '"') {
            if (*p == '\\') {
                if (++p >= end) return fail("bad escape");
                char c = *p++;
                if (c == 'u') {   // \uXXXX: keep ASCII, replace the rest (descriptions only)
                    if (end - p < 4) return fail("bad \\u escape");
                    unsigned v = unsigned(std::strtoul(std::string(p, 4).c_str(), nullptr, 16)); p += 4;
                    out += v < 128 ? char(v) : '?';
                } else out += c == 'n' ? '\n' : c == 't' ? '\t' : c == 'r' ? '\r' : c == 'b' ? '\b' : c == 'f' ? '\f' : c;
            } else out += *p++;
        }
        if (p >= end) return fail("unterminated string");
        ++p; return true;
    }
    bool value(JValue& v, int depth) {
        if (depth > 32) return fail("nesting too deep");
        ws();
        if (p >= end) return fail("unexpected end");
        if (*p == '{') {
            v.type = JValue::Obj; ++p; ws();
            if (p < end && *p == '}') { ++p; return true; }
            for (;;) {
                ws(); std::string k; if (!str(k)) return false;
                ws(); if (p >= end || *p != ':') return fail("expected ':'"); ++p;
                JValue child; if (!value(child, depth + 1)) return false;
                v.o.emplace_back(std::move(k), std::move(child));
                ws(); if (p < end && *p == ',') { ++p; continue; }
                if (p < end && *p == '}') { ++p; return true; }
                return fail("expected ',' or '}'");
            }
        }
        if (*p == '[') {
            v.type = JValue::Arr; ++p; ws();
            if (p < end && *p == ']') { ++p; return true; }
            for (;;) {
                JValue child; if (!value(child, depth + 1)) return false;
                v.a.push_back(std::move(child));
                ws(); if (p < end && *p == ',') { ++p; continue; }
                if (p < end && *p == ']') { ++p; return true; }
                return fail("expected ',' or ']'");
            }
        }
        if (*p == '"') { v.type = JValue::Str; return str(v.s); }
        if (lit("true")) { v.type = JValue::Bool; v.b = true; return true; }
        if (lit("false")) { v.type = JValue::Bool; v.b = false; return true; }
        if (lit("null")) { v.type = JValue::Null; return true; }
        char* e = nullptr;
        std::string tok(p, size_t(std::min<ptrdiff_t>(end - p, 64)));
        double d = std::strtod(tok.c_str(), &e);
        if (e == tok.c_str()) return fail("bad value");
        p += (e - tok.c_str()); v.type = JValue::Num; v.n = d; return true;
    }
};

bool shape4(const JValue* v, int out[4]) {
    if (!v || v->type != JValue::Arr || v->a.size() != 4) return false;
    for (int i = 0; i < 4; ++i) { if (v->a[i].type != JValue::Num) return false; out[i] = int(v->a[i].n); }
    return true;
}

bool tensor(const JValue* e, const std::vector<uint8_t>& blob, std::vector<int> expect, std::vector<uint16_t>& out, std::string& err, const std::string& what) {
    if (!e || e->type != JValue::Obj) { err = what + ": missing tensor entry"; return false; }
    if (e->str("dtype") != "float16") { err = what + ": dtype must be float16"; return false; }
    const JValue* sh = e->get("shape");
    if (!sh || sh->type != JValue::Arr || sh->a.size() != expect.size()) { err = what + ": bad shape rank"; return false; }
    size_t count = 1;
    for (size_t i = 0; i < expect.size(); ++i) {
        if (int(sh->a[i].n) != expect[i]) { err = what + ": shape mismatch at dim " + std::to_string(i); return false; }
        count *= size_t(expect[i]);
    }
    double off = e->num("offset", -1);
    if (off < 0 || size_t(off) + count * 2 > blob.size()) { err = what + ": offset/size outside the weights blob"; return false; }
    out.resize(count);
    std::memcpy(out.data(), blob.data() + size_t(off), count * 2);   // little-endian fp16 on every target we build for
    return true;
}

} // namespace

float halfToFloat(uint16_t h) {
    uint32_t sign = uint32_t(h & 0x8000) << 16, exp = (h >> 10) & 0x1F, mant = h & 0x3FF, bits;
    if (exp == 0) {
        if (mant == 0) bits = sign;
        else { exp = 127 - 15 + 1; while (!(mant & 0x400)) { mant <<= 1; --exp; } mant &= 0x3FF; bits = sign | (exp << 23) | (mant << 13); }
    } else if (exp == 31) bits = sign | 0x7F800000 | (mant << 13);
    else bits = sign | ((exp - 15 + 127) << 23) | (mant << 13);
    float f; std::memcpy(&f, &bits, 4); return f;
}

uint16_t floatToHalf(float f) {
    uint32_t x; std::memcpy(&x, &f, 4);
    uint32_t sign = (x >> 16) & 0x8000;
    uint32_t absx = x & 0x7FFFFFFF;
    if (absx >= 0x7F800000) return uint16_t(sign | 0x7C00 | (absx > 0x7F800000 ? 0x200 : 0));   // inf / nan
    if (absx >= 0x477FF000) return uint16_t(sign | 0x7C00);                                        // overflow → inf
    if (absx < 0x38800000) {                                                                        // subnormal half
        if (absx < 0x33000000) return uint16_t(sign);
        uint32_t mant = (absx & 0x7FFFFF) | 0x800000; int shift = 113 - int(absx >> 23) + 13;
        uint32_t half = mant >> shift, rem = mant & ((1u << shift) - 1), mid = 1u << (shift - 1);
        if (rem > mid || (rem == mid && (half & 1))) ++half;
        return uint16_t(sign | half);
    }
    uint32_t half = ((absx >> 13) - (112u << 10)), rem = absx & 0x1FFF;
    if (rem > 0x1000 || (rem == 0x1000 && (half & 1))) ++half;
    return uint16_t(sign | half);
}

const FusionContract::Group* FusionContract::group(const std::string& name) const {
    for (auto& g : groups) if (g.name == name) return &g;
    return nullptr;
}

bool FusionCoreModel::load(const std::string& manifestJson, const std::vector<uint8_t>& weights, std::string& err) {
    *this = FusionCoreModel{};
    JReader r{manifestJson.data(), manifestJson.data() + manifestJson.size(), {}};
    JValue root;
    if (!r.value(root, 0) || root.type != JValue::Obj) { err = "manifest JSON: " + (r.err.empty() ? std::string("not an object") : r.err); return false; }
    format = root.str("format");
    if (format != "neonswarm-fusion-core-v1") { err = "unknown manifest format '" + format + "'"; return false; }
    int inShape[4], outShape[4];
    const JValue* in = root.get("input"); const JValue* out = root.get("output");
    if (!in || !shape4(in->get("shape_nhwc"), inShape) || !out || !shape4(out->get("shape_nhwc"), outShape)) { err = "manifest: input/output shape_nhwc missing"; return false; }
    height = inShape[1]; width = inShape[2]; cin = inShape[3]; outChannels = outShape[3];
    const JValue* layers = root.get("layers");
    if (!layers || layers->type != JValue::Arr || layers->a.size() < 3) { err = "manifest: layers missing"; return false; }
    const JValue& first = layers->a.front(); const JValue& last = layers->a.back();
    if (first.str("op") != "SPACE_TO_DEPTH" || last.str("op") != "DEPTH_TO_SPACE") { err = "manifest: expected SPACE_TO_DEPTH … DEPTH_TO_SPACE"; return false; }
    block = int(first.num("block", 0));
    if (block < 1 || int(last.num("block", 0)) != block) { err = "manifest: inconsistent space-to-depth block"; return false; }
    // Exports before the "order" key existed were already CRD (PyTorch pixel_unshuffle); anything else is unsupported.
    for (const JValue* l : {&first, &last}) { std::string o = l->str("order"); if (!o.empty() && o != "CRD") { err = "manifest: space-to-depth order " + o + " unsupported"; return false; } }
    int c = cin * block * block;
    for (size_t i = 1; i + 1 < layers->a.size(); ++i) {
        const JValue& L = layers->a[i];
        if (L.str("op") != "CONV_2D") { err = "manifest: unsupported op " + L.str("op"); return false; }
        FusionConv cv;
        cv.name = L.str("name");
        const JValue* k = L.get("kernel");
        if (!k || k->type != JValue::Arr || k->a.size() != 2) { err = cv.name + ": kernel missing"; return false; }
        cv.kh = int(k->a[0].n); cv.kw = int(k->a[1].n);
        std::string pad = L.str("padding");
        cv.samePadding = pad == "SAME";
        if (!cv.samePadding && pad != "VALID") { err = cv.name + ": padding must be SAME or VALID"; return false; }
        if (!cv.samePadding && (cv.kh != 1 || cv.kw != 1)) { err = cv.name + ": VALID padding only for 1x1 (size-preserving graph)"; return false; }
        if (cv.samePadding && (cv.kh % 2 == 0 || cv.kw % 2 == 0)) { err = cv.name + ": SAME padding needs odd kernels"; return false; }
        cv.relu = L.flag("fused_relu", false); cv.residual = L.flag("residual_add_input", false);
        const JValue* f = L.get("filter");
        const JValue* fs = f ? f->get("shape") : nullptr;
        if (!fs || fs->type != JValue::Arr || fs->a.size() != 4) { err = cv.name + ": filter shape missing"; return false; }
        cv.cout = int(fs->a[0].n); cv.cin = int(fs->a[3].n);
        if (cv.cin != c) { err = cv.name + ": expects " + std::to_string(cv.cin) + " input channels, graph has " + std::to_string(c); return false; }
        if (cv.residual && cv.cin != cv.cout) { err = cv.name + ": residual needs cin == cout"; return false; }
        if (!tensor(f, weights, {cv.cout, cv.kh, cv.kw, cv.cin}, cv.weight, err, cv.name + ".w") ||
            !tensor(L.get("bias"), weights, {cv.cout}, cv.bias, err, cv.name + ".b")) return false;
        c = cv.cout;
        convs.push_back(std::move(cv));
    }
    if (convs.empty()) { err = "manifest: no convolutions"; return false; }
    if (c != outChannels * block * block) { err = "manifest: last conv has " + std::to_string(c) + " channels, DEPTH_TO_SPACE needs " + std::to_string(outChannels * block * block); return false; }
    if (height % block || width % block) { err = "manifest: frame size not a multiple of the block"; return false; }

    const JValue* ct = root.get("contract");
    if (!ct || ct->type != JValue::Obj) { err = "manifest has no \"contract\" block (re-export with the current nsfg.export)"; return false; }
    contract.useMv = ct->flag("use_mv", true); contract.useMasks = ct->flag("use_masks", true);
    contract.useAux = ct->flag("use_aux", false); contract.useFwd = ct->flag("use_fwd", false);
    contract.fuseDown = int(ct->num("fuse_down", 1));
    contract.bornWindow = float(ct->num("born_window", 1.0)); contract.lifeS = float(ct->num("life_s", 3.0)); contract.tickS = float(ct->num("tick_s", 1.0 / 60.0));
    if (const JValue* pl = ct->get("planes"); pl && pl->type == JValue::Arr) for (auto& v : pl->a) contract.planes.push_back(v.s);
    int total = 0;
    if (const JValue* gs = ct->get("groups"); gs && gs->type == JValue::Arr)
        for (auto& g : gs->a) {
            FusionContract::Group grp{g.str("name"), int(g.num("offset", -1)), int(g.num("channels", 0))};
            if (grp.offset != total || grp.channels <= 0) { err = "contract: group " + grp.name + " is not contiguous"; return false; }
            total += grp.channels; contract.groups.push_back(grp);
        }
    if (total != cin) { err = "contract: groups cover " + std::to_string(total) + " channels, input has " + std::to_string(cin); return false; }
    return true;
}

bool FusionCoreModel::runtimeSupported(std::string& why) const {
    const char* known[] = {"born", "dying", "particle", "solid", "youth", "doom"};
    for (auto& p : contract.planes) {
        bool ok = false; for (auto* k : known) ok = ok || p == k;
        if (!ok) { why = "unknown plane '" + p + "'"; return false; }
    }
    if (contract.useFwd) { why = "forward-warp (splat) inputs are not implemented in the runtime shaders yet"; return false; }
    if (contract.fuseDown < 1 || contract.fuseDown > 4) { why = "fuse_down " + std::to_string(contract.fuseDown) + " unsupported"; return false; }
    const size_t np = contract.planes.size();
    std::vector<std::pair<std::string, int>> expect = {{"f0", 3}, {"f1", 3}};
    if (contract.useMv) { expect.push_back({"w0", 3}); expect.push_back({"w1", 3}); }
    if (np) { expect.push_back({"m0", int(np)}); expect.push_back({"m1", int(np)}); }
    if (expect.size() != contract.groups.size()) { why = "unexpected input groups"; return false; }
    for (size_t i = 0; i < expect.size(); ++i)
        if (contract.groups[i].name != expect[i].first || contract.groups[i].channels != expect[i].second) { why = "unexpected input group " + contract.groups[i].name; return false; }
    if (outChannels != 4) { why = "output must have 4 channels"; return false; }
    return true;
}

void FusionCoreModel::reference(const float* x, int h, int w, float* y) const {
    const int b = block, H = h / b, W = w / b;
    std::vector<float> cur(size_t(H) * W * size_t(s2dChannels())), nxt, wf, bf;
    // SPACE_TO_DEPTH, CRD: s2d channel = c*b*b + dy*b + dx.
    for (int Y = 0; Y < H; ++Y) for (int X = 0; X < W; ++X) for (int c = 0; c < cin; ++c)
        for (int dy = 0; dy < b; ++dy) for (int dx = 0; dx < b; ++dx)
            cur[(size_t(Y) * W + X) * s2dChannels() + size_t(c) * b * b + dy * b + dx] = x[(size_t(c) * h + size_t(Y * b + dy)) * w + X * b + dx];
    int C = s2dChannels();
    for (const FusionConv& cv : convs) {
        wf.resize(cv.weight.size()); bf.resize(cv.bias.size());
        for (size_t i = 0; i < wf.size(); ++i) wf[i] = halfToFloat(cv.weight[i]);
        for (size_t i = 0; i < bf.size(); ++i) bf[i] = halfToFloat(cv.bias[i]);
        nxt.assign(size_t(H) * W * cv.cout, 0.0f);
        const int py = cv.samePadding ? cv.kh / 2 : 0, px = cv.samePadding ? cv.kw / 2 : 0;
        for (int Y = 0; Y < H; ++Y) for (int X = 0; X < W; ++X) {
            float* o = &nxt[(size_t(Y) * W + X) * cv.cout];
            for (int oc = 0; oc < cv.cout; ++oc) {
                double acc = bf[oc];
                for (int ky = 0; ky < cv.kh; ++ky) {
                    int sy = Y + ky - py; if (sy < 0 || sy >= H) continue;
                    for (int kx = 0; kx < cv.kw; ++kx) {
                        int sx = X + kx - px; if (sx < 0 || sx >= W) continue;
                        const float* in = &cur[(size_t(sy) * W + sx) * C];
                        const float* wt = &wf[((size_t(oc) * cv.kh + ky) * cv.kw + kx) * cv.cin];
                        for (int ic = 0; ic < cv.cin; ++ic) acc += double(wt[ic]) * double(in[ic]);
                    }
                }
                float v = float(acc);
                if (cv.relu && v < 0) v = 0;
                if (cv.residual) v += cur[(size_t(Y) * W + X) * C + oc];
                o[oc] = v;
            }
        }
        cur.swap(nxt); C = cv.cout;
    }
    // DEPTH_TO_SPACE, CRD: full-res channel c at (Y*b+dy, X*b+dx) = s2d channel c*b*b + dy*b + dx.
    for (int Y = 0; Y < H; ++Y) for (int X = 0; X < W; ++X) for (int c = 0; c < outChannels; ++c)
        for (int dy = 0; dy < b; ++dy) for (int dx = 0; dx < b; ++dx)
            y[(size_t(c) * h + size_t(Y * b + dy)) * w + X * b + dx] = cur[(size_t(Y) * W + X) * C + size_t(c) * b * b + dy * b + dx];
}

double FusionCoreModel::gmac(int h, int w) const {
    double px = double(h / block) * double(w / block), m = 0;
    for (auto& cv : convs) m += double(cv.cin) * cv.cout * cv.kh * cv.kw;
    return m * px / 1e9;
}

} // namespace neonrt
