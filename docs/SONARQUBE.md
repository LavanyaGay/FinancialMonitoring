# SonarQube

The quality gate runs locally in Docker — no SonarCloud account, no Java on the
host (the scanner runs in a container too).

## Latest scan

| Metric | Result |
|---|---|
| **Quality Gate** | **PASSED** |
| Bugs | 0 |
| Vulnerabilities | 0 |
| Code smells | 0 |
| Security hotspots | 0 |
| Coverage | 97.3% |
| Duplication | 0.0% |
| Technical debt | 0 min |
| Maintainability / Reliability / Security | **A / A / A** |
| Lines of code | 2,258 |

## Running it

```bash
docker compose --profile quality up -d         # SonarQube on :9000
make sonar                                     # coverage + scan + gate
```

First boot takes a couple of minutes. The default login is `admin` / `admin`;
SonarQube forces a password change before the API accepts requests.

### What `make sonar` does

1. `pytest --cov --cov-report=xml` → `coverage.xml`
2. Runs `sonarsource/sonar-scanner-cli` in Docker, attached to the compose
   network so it can reach `http://financialsystem-sonarqube:9000`
3. Waits on the quality gate (`sonar.qualitygate.wait=true`) and fails the
   command if the gate fails

### Why the scanner runs in Docker

`sonar-scanner` needs a JRE. Running the official scanner image avoids
installing Java on the host and pins the scanner version. The repository is
mounted at `/usr/src`, which is why `relative_files = true` is set under
`[tool.coverage.run]` — without it, `coverage.xml` records absolute host paths
that the containerised scanner cannot map, and coverage silently reports **0%**.

## Issues this gate caught

Both were real and both are fixed — see `docs/04_CODE_REVIEW.md` §1.12–1.13.

| Rule | Severity | Finding |
|---|---|---|
| `secrets:S6698` | **Blocker** | A PostgreSQL password literal in `app/config.py` |
| `python:S5863` | Major | Assertions comparing identical expressions |

## A caveat about "PASSED"

The default *Sonar way* gate measures **new code** against a reference period.
On a first analysis there is no new-code period, so the gate can report PASSED
while overall issues exist — it did exactly that on the first run here, with a
blocker vulnerability open. **Read the measures, not just the gate**, until a
baseline exists. The numbers above are the overall figures, not new-code only.

## CI

```yaml
- run: pip install -r requirements.txt
- run: pytest --cov --cov-report=xml
- uses: sonarsource/sonarqube-scan-action@v4
  env:
    SONAR_TOKEN: ${{ secrets.SONAR_TOKEN }}
    SONAR_HOST_URL: ${{ secrets.SONAR_HOST_URL }}
```

`sonar.qualitygate.wait=true` is already set in `sonar-project.properties`, so
the build fails on a gate breach.
