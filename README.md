# School Safety Index

Safety scores for U.S. public schools, built from federal incident data.
Live at https://schoolsafetyindex.com.

## Run it locally

```bash
make up
```

This builds the sample database (216 schools in three states) and serves the
site at http://localhost:8080.

## API

The JSON API is read-only and needs no key.

- Interactive docs: http://localhost:8080/docs
- OpenAPI schema: http://localhost:8080/openapi.json
- Health check: http://localhost:8080/api/health

Without Docker, `make dev` serves the same API on http://localhost:8001.

## More

- Design and rationale: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Deploy and operations: [docs/OPERATIONS.md](docs/OPERATIONS.md)
