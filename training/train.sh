#!/bin/bash
# Trains the pilot model and evaluates it; extra arguments are passed on (e.g. ./train.sh --name nomv --no-mv). Resumable.
cd "$(dirname "$0")" && exec .venv/bin/python -m nsfg.train --data data/pilot-v0 "$@"
