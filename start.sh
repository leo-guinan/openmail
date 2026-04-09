#!/bin/bash
# OpenMail — Start the server and seed the database.
cd "$(dirname "$0")"

# Seed the database
python -m src.seed

# Start the API server
python -m src.api
