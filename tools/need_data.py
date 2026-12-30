"""Shared input check of the analysis scripts: say what is missing and stop with exit code 1, never print an empty result."""
import os

HINT = 'The per-frame logs (frames.csv), run.json files and traces are not released; data/jobs.csv holds the value per job and tools/reproduce_tables.py rebuilds the tables from it.'


def stop(what):
    raise SystemExit(f'ERROR: {what}\n{HINT}')


def need_dirs(paths):
    """Every path must be a folder."""
    gone = [p for p in paths if not os.path.isdir(p)]
    if gone: stop(f"no such folder: {', '.join(gone[:3])}{f' and {len(gone) - 3} more' if len(gone) > 3 else ''}")


def job_dirs(run_dir, name='summary.json'):
    """The job folders of a launch that hold this file."""
    return [os.path.join(run_dir, j) for j in sorted(os.listdir(run_dir)) if os.path.exists(os.path.join(run_dir, j, name))]


def need_frames(run_dirs):
    """Every launch must be a folder with at least one job, and every job with a summary must have its frames.csv."""
    need_dirs(run_dirs)
    for r in run_dirs:
        jobs = set(job_dirs(r)) | set(job_dirs(r, 'frames.csv'))
        if not jobs: stop(f'no job folder with summary.json or frames.csv in {r}')
        gone = [j for j in sorted(jobs) if not os.path.exists(os.path.join(j, 'frames.csv'))]
        if gone: stop(f'frames.csv missing in {gone[0]}' + (f' and {len(gone) - 1} more jobs' if len(gone) > 1 else ''))
