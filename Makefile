.PHONY: install test run docker-up docker-down capacity lint

install:
	pip install -r requirements.txt

test:
	PYTHONPATH=src python3 -m unittest discover -s tests -v

run:
	PYTHONPATH=src uvicorn docforensics.api.app:app --host 0.0.0.0 --port 8000 --reload

capacity:
	PYTHONPATH=src python3 scripts/capacity_calc.py --files 20000 --pages 3 --hours 2

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

lint:
	ruff check src tests scripts
