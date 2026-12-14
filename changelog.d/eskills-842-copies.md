- Pack chart views: the local list of chart wording keys is gone; which keys are drawn is capsule-viewer's (#780).
- ARD demo: the countersign line prints capsulectl's own sentence of what the countersignature covers, in place of the
  demo's wording (#785).
- ARD demo: `reset` also checks the sellers' MCP ports, and the DNS-AID zone is read in one place (#788).
- tau2-live: a case is rolled up by the shared all-of rule, so a criterion with no verdict or an unknown one is refused
  (#788).
- Backfill: `source_ref.digest_alg` is now written `SHA-256`. Runs written before say `sha256`; both are the same
  digest, and a resumed run skips what either imported (#788).
- tau2-live: `report.py` writes capsulectl's own report page for the deal and the airline's column links it, and the
  report page's notes match what the demo does (#779).
