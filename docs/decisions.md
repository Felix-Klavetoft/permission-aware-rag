## 2026-11-30: Saknad klassning

**Beslut:** Dokument som saknar klassning räknas som "saknas" med `dict.get()` och ett standardvärde istället för none då det kan flaggas / uppmärksammas som ett error.

**Varför:** Programmet ska inte krascha på felaktiga poster utan fortfarande generera önskat resultat med kontext, och "saknas" är tydligare än None i rapporten. None går dessutom inte att sortera tillsammans med text.

**Alternativ:** Hoppa över dokumentet. Valdes bort, eftersom felaktiga poster ska synas i rapporten och inte döljas. Hoppas dokument över ser man inte brister

## 2026-12-01: Find_shared_with

**Beslut:** Dokument som har blivit överdelade trots sin klassning ska returneras i ett resultat.

**Varför:** Överdelning av dokument innebär en säkerhetsrisk och delning av känslig information och data. Allt flaggas enligt regel förutom DOC-007 som inte flagats av regel 2, den är "confidental" men delas ändå med group "extern-revisor" - Detta flaggas inte eftersom delaren av dokumentet tillhör "ekonomi"

**Alternativ:** Flagga delning av dokumentet, kan hindra arbetsätt och att relevant data når fram till korrekt mottagare, avväg.

**Tillägg:** Tom sträng i "classification" behandlas som saknas och inte okänd, detta för att vi definierat värdet "none", genom att ge none ett värde så får vi inga osynliga buggar eller att det skippar dokument för att det saknar klassning utan även det returnerar ett läsbart värde.

## 2026-12-02: Find_duplicate_id / find_missing_id / find_invalid_dates / find_empty_groups / find_user / visible_documents

**Logg:** 
