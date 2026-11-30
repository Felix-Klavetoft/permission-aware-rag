## 2026-11-30: Saknad klassning

**Beslut:** Dokument som saknar klassning räknas som "saknas" med `dict.get()` och ett standardvärde istället för none då det kan flaggas / uppmärksammas som ett error.

**Varför:** Programmet ska inte krascha på felaktiga poster utan fortfarande generera önskat resultat med kontext, och "saknas" är tydligare än None i rapporten. None går dessutom inte att sortera tillsammans med text.

**Alternativ:** Hoppa över dokumentet. Valdes bort, eftersom felaktiga poster ska synas i rapporten och inte döljas. Hoppas dokument över ser man inte brister