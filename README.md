# django-branchkeeper

Gives each Git branch a Django database whose schema matches that branch's
migrations. Branches without schema changes share the base branch's
database. A branch that adds migrations gets its own copy, so switching
branches never runs migrations backwards.

**Status:** pre-alpha, under construction. Nothing here is usable yet.

## Supported versions

- Python 3.12, 3.13, 3.14
- Django 5.2 LTS and 6.1
- PostgreSQL (the first supported backend)
- Linux and macOS

## Development

``` bash
uv venv
uv pip install -e ".[dev,postgres]"
pytest
```

PostgreSQL integration tests are skipped unless `BRANCHKEEPER_TEST_POSTGRES`
holds a connection URL.

## License

MIT. See `LICENSE`.
