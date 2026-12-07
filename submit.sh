#!/bin/bash
#SBATCH --job-name=transcribe
#SBATCH --time=8:00:00
#SBATCH --cpus-per-task=4
#SBATCH --output=slurm_logs/transcribe_%j.out
#SBATCH --error=slurm_logs/transcribe_%j.err
python -m transcription.pipeline.runner --path /shared/in/REPLACE_ME.wav
