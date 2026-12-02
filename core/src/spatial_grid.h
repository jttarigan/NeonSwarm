// spatial_grid.h — uniform grid over the arena for neighbour queries.
//
// Rebuilt every tick with a counting sort (no allocations after reset). Item
// order inside a cell follows insertion index, so queries are deterministic.
#pragma once
#include <cstdint>
#include <vector>
#include <cmath>
#include "vec2.h"

namespace neon {

class SpatialGrid {
public:
    void reset(Bounds bounds, float cellSize, uint32_t maxItems) {
        bounds_ = bounds; cell_ = cellSize;
        nx_ = static_cast<uint32_t>(std::ceil(bounds.halfW * 2.0f / cellSize)) + 1;
        ny_ = static_cast<uint32_t>(std::ceil(bounds.halfH * 2.0f / cellSize)) + 1;
        cellStart_.assign(nx_ * ny_ + 1, 0);
        cellOf_.assign(maxItems, 0);
        items_.assign(maxItems, 0);
        count_ = 0;
    }

    // Positions must lie inside bounds (callers clamp entities to the arena).
    void build(const float* xs, const float* ys, uint32_t n) {
        count_ = n;
        std::fill(cellStart_.begin(), cellStart_.end(), 0u);
        for (uint32_t i = 0; i < n; ++i) {
            uint32_t c = cellIndex(xs[i], ys[i]);
            cellOf_[i] = c;
            ++cellStart_[c + 1];
        }
        for (size_t c = 0; c < cellStart_.size() - 1; ++c) cellStart_[c + 1] += cellStart_[c];
        // Fill using a cursor copy so order within a cell is ascending by index.
        cursor_ = cellStart_;
        for (uint32_t i = 0; i < n; ++i) items_[cursor_[cellOf_[i]]++] = i;
    }

    // Calls fn(itemIndex) for every item whose cell intersects the query box.
    template <typename Fn>
    void query(Vec2 centre, float radius, Fn&& fn) const {
        uint32_t cx0, cy0, cx1, cy1;
        cellCoords(centre.x - radius, centre.y - radius, cx0, cy0);
        cellCoords(centre.x + radius, centre.y + radius, cx1, cy1);
        for (uint32_t cy = cy0; cy <= cy1; ++cy)
            for (uint32_t cx = cx0; cx <= cx1; ++cx) {
                uint32_t c = cy * nx_ + cx;
                for (uint32_t k = cellStart_[c]; k < cellStart_[c + 1]; ++k) fn(items_[k]);
            }
    }

private:
    void cellCoords(float x, float y, uint32_t& cx, uint32_t& cy) const {
        float fx = (x + bounds_.halfW) / cell_;
        float fy = (y + bounds_.halfH) / cell_;
        int ix = static_cast<int>(std::floor(fx)), iy = static_cast<int>(std::floor(fy));
        ix = ix < 0 ? 0 : (ix >= static_cast<int>(nx_) ? static_cast<int>(nx_) - 1 : ix);
        iy = iy < 0 ? 0 : (iy >= static_cast<int>(ny_) ? static_cast<int>(ny_) - 1 : iy);
        cx = static_cast<uint32_t>(ix); cy = static_cast<uint32_t>(iy);
    }
    uint32_t cellIndex(float x, float y) const { uint32_t cx, cy; cellCoords(x, y, cx, cy); return cy * nx_ + cx; }

    Bounds bounds_{};
    float cell_ = 1.0f;
    uint32_t nx_ = 1, ny_ = 1, count_ = 0;
    std::vector<uint32_t> cellStart_, cursor_, cellOf_, items_;
};

} // namespace neon
