web: sh -c "python -m database.seed_data && exec gunicorn 'run:app' --bind 0.0.0.0:${PORT:-5000} --workers 2 --timeout 120"
