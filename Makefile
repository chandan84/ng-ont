.PHONY: install schema test sample validate eval optimize db-scan api fuseki site unity-bundle up

install:
	pip install -e ".[all]"

schema:
	gen-owl schema/sop.yaml > schema/sop.owl.ttl
	gen-shacl schema/sop.yaml > schema/sop.shacl.ttl

test: schema
	pytest -q

sample: schema
	python tools/sample_release.py

validate:
	pyshacl -s schema/sop.shacl.ttl -i none -f human release/ontology.ttl

eval:
	python -m ngont.evaluate --gold tests/gold --min-precision 0.90

optimize:
	python -m ngont.optimize --gold tests/gold --budget light

db-scan:
	bash scripts/db_scan.sh

api:
	uvicorn ngont.api:app --host 0.0.0.0 --port 8000

fuseki:
	fuseki-server --update --file=release/ontology.ttl /sop

site:
	python tools/embed_files.py

unity-bundle:
	python -c "from ngont.unity_export import bundle; print(bundle())"

up:
	podman compose up -d
