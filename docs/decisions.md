## 2026-11-30: Saknad klassning

**Beslut:** Saknad klassning räknas som `"saknas"`. Både tom sträng (`""`) och `None` behandlas som saknat värde, inte som en okänd klassning.

**Varför:** Felen ska synas i rapporten utan att förväxlas med klassningar som inte finns i listan över tillåtna värden.

**Alternativ:** Hoppa över dokumentet. Valdes bort eftersom felaktiga poster då skulle döljas.

## 2026-12-01: Find_shared_with

**Beslut:** Regel 2 flaggar Restricted-dokument som delas med `extern-revisor`. DOC-007 flaggas inte av regel 2 eftersom det är klassat Confidential, även om det delas med `extern-revisor`.

**Varför:** Regeln är avgränsad till Restricted-dokument; DOC-007 matchar därför inte klassningsvillkoret.

**Alternativ:** Ändra klassningsvillkoret för regel 2 så att även Confidential dokument flaggas. Valdes bort för att behålla regeln avgränsad till Restricted.

## 2026-12-02: Saknade fält och räkning

**Klassning:** En saknad `classification`-nyckel får standardvärdet `"saknas"`; `None` och `""` behandlas också som saknade.

**Behörighetsgrupper:** Om `allowed_groups` saknas används `[]`, samma värde som för en tom behörighetslista.

**ID och `count_by`:** `count_by` använder `"saknas"` som standardvärde när det efterfrågade fältet saknas. Ett saknat `id` räknas därför under `"saknas"`; `find_duplicate_ids` flaggar det om fler än ett dokument saknar ID. Ett enstaka saknat ID får ingen egen rapportpost.

**Ändringsdatum:** Ett saknat `last_modified` behandlas som ogiltigt eftersom datumparsningen misslyckas och fångas av kontrollen.

## 2026-12-02: Rapport- och sökläge

**Beslut:** Utan användarnamn byggs rapporten, skrivs ut och sparas i `reports/report.md`. Med användarnamn körs endast sökningen och rapporten skrivs inte ut eller sparas. Om sökord saknas visas alla dokument som användaren får se.

**Varför:** Sökresultaten ska vara tydliga och följa användarens behörigheter. Att visa alla synliga dokument när sökord saknas låter användaren bläddra utan att kringgå behörighetsfiltret.

## 2026-12-02: Restricted-dokument och avdelningsgrupper

**Regel:** För Restricted-dokument är den egna avdelningens grupp den rätta gruppen (`HR` → `hr`, `Ekonomi` → `ekonomi`, `IT` → `it`, `Ledning` → `ledning`, `Sälj` → `salj`); `ledning` är dessutom ett tillåtet undantag för alla avdelningar.

**Kontroll:** DOC-002 (HR) tillåter `hr` och `ledning`, så ledningsundantaget behövs. Kopian av DOC-012 (IT) tillåter även `salj`, vilket gör att `lina.ost` kan se den; gruppen `salj` hör till Sälj, inte IT. Den nya rapportregeln flaggar även andra avvikande grupper, som redan kan fångas av rapportens övriga kontroller.

**Datakvalitetsrisk:** DOC-012-kopian har samma ID som originalet, men annan behörighetslista. Rapporten visar ID:t för dubbletten, inte två unika poster, och kan därför inte skilja de två DOC-012 åt. Ett system som slår upp dokument enbart på ID kan också låta kopian skugga originalet eller tvärtom; dubblerat ID och felaktig delning förstärker därmed varandra.

**Avgränsning:** Regeln gäller bara `Restricted`; grupperna jämförs via den uttryckliga mappningen ovan, inte genom att normalisera avdelningsnamn med `lower()`.
