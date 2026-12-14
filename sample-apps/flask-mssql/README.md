# Flask Sample app with MSSQL
It runs **single-threaded**

## Getting started

From `sample-apps/flask-mssql`, start SQL Server.

```bash
docker compose -f ../databases/docker-compose.yml up -d mssql_database
```

Once the database is ready, run `make run` to start the app with Zen enabled or `make runZenDisabled` to start it without Zen.

- You'll be able to access the Flask Server at : [localhost:8104](http://localhost:8104)
- To test a sql injection enter the following dog name : `Malicious dog', 1); -- `
