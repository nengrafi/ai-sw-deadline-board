.PHONY: help install test build offline serve clean

help:
	@echo "make install  - 의존성 설치"
	@echo "make test     - 파이프라인 테스트 (네트워크 불필요)"
	@echo "make build    - 실제 사이트에서 수집 후 public/ 생성"
	@echo "make offline  - fixture 로 public/ 생성 (네트워크 없이 확인)"
	@echo "make serve    - http://localhost:8000 에서 미리보기"
	@echo "make clean    - public/ 과 수집 캐시 삭제"

install:
	pip install -r requirements-dev.txt

test:
	python -m pytest -q

build:
	python scripts/fetch_and_build.py --out public

offline:
	python scripts/fetch_and_build.py --offline --out public

serve:
	@echo "http://localhost:8000 으로 접속하세요 (Ctrl+C 로 종료)"
	python -m http.server 8000 --directory public

clean:
	rm -rf public data/cache/*.json
