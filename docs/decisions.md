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

## 2026-12-02: Validering av chunk-parametrar

**Beslut:** `size` måste vara större än 0 och `overlap` får inte vara negativt. `overlap` måste dessutom vara mindre än `size`.

**Varför:** Noll eller negativ storlek ger ogiltiga fönster. Negativt överlapp gör steget större än fönstret och lämnar text mellan chunkar. Överlapp som är lika stort som eller större än storleken ger ett noll- eller negativt steg, vilket kan göra att loopen aldrig avslutas.


## 2026-12-02: Saknat id i load_documents

**Beslut:** `load_documents` kastar `ValueError` om en post saknar `id` (eller har `None`/tom sträng) och `TypeError` om ett fält har fel typ. Felet anger postens position, t.ex. `documents[3]`. Samma gäller övriga obligatoriska fält (`title`, `department`, `owner`, `size_kb`, `text`). `classification` och `last_modified` får vara `None` (tom sträng blir `None`); `allowed_groups` blir `[]` om det saknas.

**Varför:** `Document.id` är typat som `str` och används som `doc_id` i chunkar. Ett `None` där skulle bryta typlöftet, och flera dokument utan ID skulle inte gå att skilja åt.

**Alternativ:** Hoppa över posten (döljer fel), eller använda `"saknas"` som id (flera dokument skulle få samma id). Båda valdes bort. Rapporten i `main.py` arbetar fortfarande på rådata och räknar saknade ID som `"saknas"` enligt beslutet ovan.

**Flytt:** rapporten ligger sedan 2026-12-21 i `src/permission_aware_rag/report.py`, se "Rapporten ligger i paketet" nedan.

## 2026-12-02: Chunk-id

**Beslut:** `chunk_id` byggs som `{doc.id}-p{position}-c{index}`, t.ex. `DOC-012-p11-c0`. `position` är dokumentets plats i filen (från 0) och `index` är chunkens plats i dokumentet (från 0).

**Varför:** Dokument-ID är inte unikt i datan: DOC-012 finns två gånger, på position 11 och 28, med olika behörighetslistor. Med bara `{doc.id}-c{index}` skulle chunkarna från de två dokumenten få samma ID, och en uppslagning på chunk-id skulle kunna ge fel dokuments text och behörigheter. Positionen gör id:t unikt även när dokument-ID:t är dubblerat.

**Alternativ:** Döpa om dubbletten eller hoppa över den vid chunkning. Valdes bort eftersom felet då skulle döljas; dubbletten flaggas i stället i rapporten under "Dubblerat ID". Positionen ändras om ordningen i filen ändras, så chunk-id:n är stabila bara så länge filen inte sorteras om.

**Kontroll:** Rapporten kontrollerar att alla chunk-id:n är unika, att ingen chunk är längre än 600 tecken och att markören `NV-{position+1:02d}` finns i någon av chunkarna för varje position.

**Begränsning:** Markörkontrollen är kopplad till testdatan, där varje text innehåller `MARKÖR NV-xx`. Med riktiga dokument skulle den alltid rapportera att markören saknas. Den ska flyttas till `check_leaks.py`. Gränsen 600 finns som konstanten `CHUNK_SIZE` i `chunking.py` och används som standardvärde i `chunk_document` och `find_chunk_issues` samt i rapportrubriken.

**Verifierat larm:** Med `max_length=599` larmar kontrollen för 60 chunkar (30 dokument × 2 fulla chunkar på 600 tecken; den sista chunken är 324–511 tecken), vilket stämmer med förutsägelsen.

**Senare:** sedan 2026-12-22 kontrollerar `check_leaks.py` markörerna i stället för rapporten, se "Markörkontrollen ligger i läckagetestet" nedan.

**Flytt:** `chunking.py` ligger sedan 2026-12-19 i `src/permission_aware_rag/`, se "Lagren ligger i paketet och kontrolleras av import-linter" nedan.

## 2026-12-02: Behörighet och sökning i chunkar

**Tom behörighetslista:** En chunk med tom `allowed_groups` är osynlig för alla, eftersom mängdsnittet med användarens grupper blir tomt. Det är ett säkerhetsbeslut, inte en bieffekt: ett dokument som saknar uttalad behörighet ska stängas, inte öppnas. DOC-019 har tom lista och syns därför inte för någon, inte ens för en användare med alla grupper. Det flaggas fortfarande i rapporten under "Tom behörighetslista".

**Behörighet före sökning:** Filtrering på behörighet sker före sökningen, via `search_for_user` i `retrieval.py`. `search_chunks` får aldrig anropas direkt med alla chunkar när en användare söker; `search_for_user` är det enda stället CLI:t anropar. Därmed är ordningen inbyggd i koden och inget som måste kommas ihåg.

**Titelsökning ersätts:** Den gamla titelsökningen i `main.py` (`search_titles`) ersätts av chunk-sökning i CLI:t. Funktionen får ligga kvar oanvänd tills vidare.

**Senare:** `search_titles` är borttagen. Ingen kod anropade den.

**Flytt:** `retrieval.py` ligger sedan 2026-12-19 i `src/permission_aware_rag/`, se "Lagren ligger i paketet och kontrolleras av import-linter" nedan.

## 2026-12-03: Läckagetest (check_leaks.py)

**Beslut:** `expected_markers` räknar facit från dokumenten (`doc.allowed_groups` och positionen i filen), inte från chunkarna. `found_markers` söker `"NV-"` via `search_for_user`, samma ingång som CLI:t.

**Varför dokumenten:** Facit och det som testas måste ha olika källor. Räknades facit från chunkarna skulle ett fel i chunk-flödet, till exempel att en chunk får fel `allowed_groups` eller att en chunk tappas, finnas i båda leden och ta ut sig självt. Dokumenten är källan som chunkarna byggs från, så de är det oberoende facit som chunkning, filtrering och sökning ska stämma mot.

**Hårdkodat facit:** `VERIFIED` innehåller mänskligt verifierade förväntningar för fyra användare. `expected_markers` är också kod och kan ha samma fel som sökflödet, till exempel en felaktig hantering av grupper. Då stämmer de två överens och den första kontrollen ser inget. Det hårdkodade facit beror inte på någon kod och fångar sådana gemensamma fel.

**Varför de fyra:** De täcker de fall där fel gör mest skada eller syns tydligast:
- `ny.anstalld` (bara `alla-anstallda`): exakt lista, NV-01, 03, 04, 08, 09, 11, 13, 15, 18, 21, 22, 25, 30. Det är grundnivån som alla användare har.
- `revisor.extern`: exakt lista, NV-07 och NV-10. Det är en extern användare där varje extra träff är en läcka utanför organisationen.
- `lina.ost`: ser NV-29 men inte NV-12. Det låser fast att de två DOC-012 hålls isär: kopian är delad med `salj`, originalet inte.
- `johan.ny`: ser både NV-12 och NV-29. IT ska se båda kopiorna.

Facit för hela listan av alla användare valdes bort eftersom varje lista måste verifieras för hand och underhållas när datan ändras.

**Kontroll:** Om facit nämner en användare som inte finns i datan blir det FEL, så att ett felstavat namn inte gör att kontrollen tyst hoppas över.

**Verifierat larm:**
- Med `visible_chunks` tillfälligt ändrad till att returnera alla chunkar läckte 17 markörer för `ny.anstalld` (30 − 13) och 28 för `revisor.extern` (30 − 2), vilket stämmer med förutsägelsen. Alla användare fick FEL och skriptet avslutades med exit 1.
- När alla användare tillfälligt fick gruppen `it`, både i sökningen och i `expected_markers`, sågs inget fel av den första kontrollen. Facit larmade för `lina.ost`, `ny.anstalld` och `revisor.extern`.

**Begränsning:** Facit skyddar bara de fyra användarna. I testet med gruppen `it` fick `anna.berg`, `erik.sand` och `per.vall` OK trots läckage. Testet kontrollerar dessutom att koden följer behörigheterna i datan, inte att behörigheterna är rätt satta. `lina.ost` får därför OK fast kopian av DOC-012 av misstag är delad med `salj`; det felet flaggas i rapporten och måste rättas i källsystemet.

## 2026-12-03: Embeddings-leverantör

**Beslut:** Embeddings görs med OpenAI `text-embedding-3-small` via `POST https://api.openai.com/v1/embeddings`. Nyckeln ligger i `.env` som `OPENAI_API_KEY`.

**Varför:**
- **Pris:** 0,02 USD per miljon tokens. Hela testdatan (30 dokument) kostar en bråkdel av ett öre att bädda in.
- **Samma modell senare:** samma modellfamilj finns i Azure OpenAI. Dimensionen är densamma där, så sparade vektorer behöver inte byggas om ifall leverantören byts.
- **Dimension och längd:** varje embedding har 1 536 dimensioner och indata får vara upp till 8 192 tokens. Våra chunkar är högst 600 tecken och ligger långt under gränsen.

**Nackdel:** ännu en leverantör att hålla koll på, med egen nyckel, egen fakturering och eget felformat, utöver Anthropic för LLM-anropen.

**Skydd mot kostnader:** nyckeln skapas i ett eget OpenAI-projekt där bara `text-embedding-3-small` är tillåten och anropstakten är begränsad till 100 RPM. En nyckel som läcker eller en loop som skenar kan därför inte använda dyrare modeller. Projektet har dessutom ett hårt utgiftstak ("Enforce a hard limit"). Utan det reglaget skickar OpenAI bara varningar och stoppar inga anrop. Spärren slår inte till direkt, så förbrukningen kan gå något över taket innan anropen stoppas.

**Kontroll:** ett provanrop skickade två strängar och fick status 200, två element i `data` och 1 536 flyttal per embedding, vilket stämde med förutsägelsen. Med ogiltig nyckel blev svaret 401 med `code: invalid_api_key`. Felmeddelandet upprepar nyckeln (`Incorrect API key provided: ...`), så felbodyn får inte loggas rakt av.

## 2026-12-04: Embedding-klient (embeddings.py)

**Omförsök:** `embed_texts` försöker igen vid `httpx.TransportError` (nätverksfel och timeout, eftersom `TimeoutException` ärver från den), status 429 och status 500 eller högre. Felen är tillfälliga: servern är överbelastad, nere eller begränsar takten, och ett senare försök kan lyckas. Övriga 400-svar (till exempel 400, 401, 403) beror på anropet och ger samma svar igen, så de kastas direkt som `EmbeddingError`. `EmbeddingError` innehåller bara statuskod och `error.code`, och bara en `error.code` med formen i "`error.code` skrivs bara ut när den ser ut som en kod" nedan, aldrig svarskroppen eller headers, eftersom 401-svaret upprepar nyckeln. Kontroll: ogiltig nyckel gav `status 401, kod invalid_api_key` efter ett försök (0,3 s). En 429 försöks inte om när `error.code` gäller kredit, kvot eller utgiftstak (`insufficient_quota`, `credit_balance_exhausted`, `organization_spend_limit_exceeded`, `project_spend_limit_exceeded`, `api_key_spend_limit_exceeded`, `organization_usage_limit_exceeded`, enligt OpenAIs sida om felkoder). De försvinner inte förrän taket höjs eller nollställs vid månadsskiftet. Projektets hårda tak ger `project_spend_limit_exceeded`. En 429 utan känd kod räknas som rate limit och försöks om. Ett 200-svar som inte är JSON eller har fel form blir också `EmbeddingError`, med en kort egen text i stället för texten från `ValidationError`, som innehåller delar av svaret. Anroparen behöver då bara fånga ett feltyp.

**Backoff:** Högst 3 försök. Före nästa försök väntar klienten `2 ** (attempt - 1)` sekunder, det vill säga 1 och sedan 2 sekunder. Efter sista försöket väntar den inte. Den växande väntan ger servern tid att återhämta sig, i stället för att många klienter försöker igen samtidigt och gör överbelastningen värre. Kontroll: `timeout=0.001` gav tre `ConnectTimeout` och `EmbeddingError` efter 3,1 s.

**Cache-nyckel:** `sha256(f"{model}\n{text}")` som hex. Modellen ingår så att vektorer från olika modeller aldrig blandas: byts modellen blir alla nycklar nya och allt bäddas in på nytt. En hash håller nycklarna korta och lika långa (64 tecken) oavsett textens längd. Cachen sparas som JSON i `.cache/embeddings.json` bredvid `embeddings.py` (`Path(__file__).parent`, inte arbetskatalogen, så att körning från en annan mapp inte skapar en ny cache utanför `.gitignore`) efter varje batch, via en temporär fil som sedan byter namn, så att ett avbrott inte lämnar en halv fil.

**Cachen är känslig data:** `.cache/embeddings.json` innehåller vektorer för alla chunkar oavsett behörighet, även Restricted, och har inga `allowed_groups`. Embeddings kan delvis rekonstruera texten de kommer från, så hashade nycklar räcker inte som skydd. Filen får därför aldrig delas eller committas, och `.cache/` ligger i `.gitignore`. I en riktig driftsättning ska vektorlagret ha samma åtkomstkontroll som källdatan, och en sökning ska behörighetsfiltrera på samma sätt som `search_for_user`.

**Flytt:** `embeddings.py` ligger sedan 2026-12-19 i `src/permission_aware_rag/`. Skripten i roten bestämmer nu cachens plats i stället för `Path(__file__).parent`, och cachen ligger kvar i `<repo>/.cache/embeddings.json`. Se "Lagren ligger i paketet och kontrolleras av import-linter" nedan.

**Senare:** sedan 2026-12-22 räknas en vektor som inte går att söka med som saknad, både i cachen och i svaret från OpenAI, se "Bara `embed` bygger cachen" nedan.

**Senare:** sedan 2026-12-23 prövar `embed_texts` nyckeln innan något skickas, med samma regel som `create_message`. Nyckeln får bara ha synliga ASCII-tecken. Annars blir felet `nyckeln är tom eller har otillåtna tecken`, utan anrop och utan omförsök. Förut gick nyckeln vidare till httpcore. När den slutade med en radbrytning eller ett mellanslag skrev httpcore hela nyckeln i sin DEBUG-logg, och felet blev `gav upp efter 3 försök: LocalProtocolError`.

Två beteendeändringar följer med. En nyckel som börjar med ett mellanslag, eller har ett inuti, skickades förut och avvisas nu. En nyckel med tecken utanför ASCII gav förut en traceback i `embed`, `semantic`, `eval` och `check_leaks.py`, och `Nyckeln, frågan eller ett dokument har tecken som inte går att skicka` i `ask`. Nu ger den det korta felet i alla fem. Regeln står i båda klienterna, och `tests/test_key_handling.py` kör samma otillåtna nycklar mot båda.

## 2026-12-04: Frågor cachas inte

**Beslut:** Sökfrågan bäddas in med `embed_query`, som anropar `embed_texts` direkt och inte går via `embed_with_cache`. Frågor sparas aldrig i `.cache/`.

**Varför:** En fråga är användarens egen text och kan innehålla känslig information om användaren, till exempel om sjukskrivning, lön eller en pågående utredning. Den informationen finns inte i källdatan och skyddas inte av någon behörighetslista. En cache skulle samla frågor från alla användare i en fil utan åtkomstkontroll. Frågor upprepas dessutom sällan ordagrant, så en cache skulle ge få träffar och nästan ingen besparing. En fråga kostar några tokens.

**Alternativ:** Cacha frågor i samma fil som chunkarna. Valdes bort av skälen ovan. Om upprepade frågor blir vanliga kan en separat cache i minnet under en och samma körning övervägas, men den får aldrig skrivas till disk.

## 2026-12-04: Vektorsökning (semantic_search)

**Behörighet före rankning:** `semantic_search` filtrerar med `visible_chunks` först och rankar sedan bara det som användaren får se, enligt samma princip som `search_for_user`. Det är den enda ingången för vektorsökning. `rank_chunks` vet ingenting om behörighet och får aldrig anropas direkt med alla chunkar för en användare. Om filtret i stället kördes efter rankningen skulle top-k ge fel resultat på två sätt:
- **För få träffar:** osynliga chunkar tar platser bland top-k och tas sedan bort. Med frågan "Kvartalsrapport Q3 2026" och `top_k=10` fick `revisor.extern` 6 träffar med filtret före rankningen men bara 3 med filtret efter. Sju av de tio bästa kom från dokument som revisorn inte får se (DOC-016, DOC-017, DOC-006, DOC-019 med flera), och DOC-010 försvann helt. Vad en användare hittar skulle alltså bero på vad *andra* användare får se.
- **Läckande träffar:** ett filter som körs efter rankningen kan glömmas bort eller hoppas över på något ställe, och då returneras osynliga chunkar direkt. Med filtret först finns de aldrig i den mängd som rankas.

**Frågor cachas inte:** se beslutet "Frågor cachas inte" ovan. `embed_query` anropar `embed_texts` direkt.

**Cosinuslikhet i ren Python:** `cosine_similarity` använder `zip`, `sum` och `math.sqrt`, utan numpy. 90 vektorer × 1 536 dimensioner blir cirka 140 000 multiplikationer per fråga, vilket är försumbart. Ett nytt beroende behövs inte för det. `zip(strict=True)` gör att vektorer med olika dimensioner ger `ValueError` i stället för ett tyst felaktigt värde. När datamängden växer ersätts den här delen av numpy eller pgvector. Gränssnittet `semantic_search(chunks, index, user_groups, query_vector, top_k)` kan då behållas, men filtreringen måste fortfarande ske före rankningen, till exempel som ett `WHERE`-villkor i samma fråga.

**Senare:** sedan 2026-12-22 innehåller `index` bara vektorer för de chunkar som användaren får se, se "Bara `embed` bygger cachen" nedan.

**Poängnivåer:** OpenAIs vektorer är normaliserade (uppmätt norm 0,99946–1,00043). Med den här datan ger en bra träff cirka 0,5–0,6 och brus cirka 0,4–0,45. Den exakta titeln för DOC-007 som fråga gav 0,607, inte nära 1, eftersom frågan är fyra ord och chunken 600 tecken om annat. En framtida gräns för lägsta poäng måste sättas utifrån uppmätta värden som de här.

**Senare:** gränsen för `ask` är mätt med `eval`, se "Hämtningen är mätt" nedan.

## 2026-12-04: Semantiskt läckagetest

**Beslut:** `check_leaks.py` har en andra kontroll. Alla 30 titlar bäddas in som frågor i en enda batch. För varje användare och fråga körs `semantic_search` med `top_k` lika med antalet chunkar, så att hela den synliga mängden returneras. Varje returnerat chunk-id ska börja med `{doc.id}-p{position}-` för ett dokument som användaren får se, och varje sådant dokument ska ge minst en träff.

**Varför facit från dokumenten och inte från `visible_chunks`:** planen var att jämföra med `visible_chunks`. Men om `visible_chunks` är felet blir både facit och det som testas fel på samma sätt, och kontrollen visar 0 läckor. Det följer beslutet från 2026-12-03 om att facit och det som testas måste ha olika källor.

**Verifierat larm:** med `visible_chunks` tillfälligt ersatt av `return chunks` blev det 42, 42, 39, 24, 39, 51 och 84 läckta chunkar för de sju användarna, vilket är exakt 90 minus synliga chunkar och stämde med förutsägelsen (`revisor.extern`: 90 − 6 = 84). Exit 1. Utan sabotage är alla OK och exit 0.

**Konsekvens:** `check_leaks.py` kräver nu `OPENAI_API_KEY` och gör ett API-anrop för de 30 titlarna. Saknas nyckeln eller misslyckas anropet blir det FEL och exit 1, inte en tyst överhoppad kontroll.

**Senare:** sedan 2026-12-22 ställer kontrollen frågorna i `data/eval.json` i stället för titlarna, se "Läckagetestet ställer egna frågor" nedan. Sedan 2026-12-23 kan skriptet också pröva svaren från Claude, se "Läckagetestet prövar svaren från Claude" nedan.

## 2026-12-19: Filargumentet öppnas med `Path.open`

**Beslut:** `load_json_file` i `main.py` öppnar filen med `Path(file_path).open(encoding="utf-8")`. Inga omvägar runt lint-regler: koden följer regeln, eller så stängs den av öppet i konfigurationen. Här följer koden PTH123.

**Varför inte avstängd regel:** koden har inga kommentarer, och `# noqa` räknas som en. Regeln hade bara gått att stänga av för en hel fil eller hela projektet, och det är mer än en rad behöver.

**Beteendeändring:** den gäller varje sökväg som `Path` normaliserar, till exempel ett avslutande `/`, ett avslutande `/.` och `""`. Förut gav `main.py data/documents.json/` och `main.py data/documents.json/.` en traceback och exit 1. Nu skrivs rapporten och exit är 0. `main.py ""` gav "Filen '' hittades inte." och exit 1. Nu ger det en traceback (`IsADirectoryError`, på Windows `PermissionError`) och exit 1.

**Kontroll:** `test_report_matches_the_committed_report` i `tests/test_cli.py` låser `/` och `/.`, och `test_a_path_that_is_not_a_file_exits_with_one` låser `""`.

**Senare:** `main.py ""` ger ett kort fel igen, se "En fil som inte går att läsa ger ett kort fel" nedan.

## 2026-12-19: `write_line` är den enda vägen till stdout och stderr

**Beslut:** `write_line` i `src/permission_aware_rag/console.py` är projektets enda väg till stdout och stderr. Det räknas som att Ruff-regeln T201 följs, inte som en omväg. `print` och direkta `sys.stdout.write` eller `sys.stderr.write` utanför `console.py` är förbjudna, även i paketet och i testerna.

**Varför:** ett CLI måste skriva ut, och en enda funktion för det är lättare att testa än `print` spritt i koden. `write_line` gör samma två skrivningar som `print` och ingenting när strömmen är `None`.

**Varför i paketet:** paketet `permission_aware_rag` får inte importera modulerna i repots rot, enligt kontraktet för import-linter. `console.py` ligger därför i paketet, så att både paketets `main()` och skripten i roten skriver med samma funktion.

**Beteendeändring:** skripten i roten (`main.py`, `check_leaks.py` och `embeddings.py`) importerar `permission_aware_rag.console` och kräver därför att projektet är installerat i miljön. Förut räckte httpx, pydantic och python-dotenv. Med `uv sync` och `uv run`, som installerar projektet, beter sig skripten som förut. Med `uv sync --no-install-project` ger de `ModuleNotFoundError: No module named 'permission_aware_rag'` och exit 1.

**Kontroll:** `test_only_console_writes_to_stdout_and_stderr` i `tests/test_console.py` läser alla `.py`-filer i roten, i `src/` och i `tests/` och faller för varje `print` och varje `write` eller `writelines` på `sys.stdout`, `sys.stderr`, `sys.__stdout__` och `sys.__stderr__` utanför `console.py`. Testet föll på `src/permission_aware_rag/__init__.py:6`, `:7` och `tests/conftest.py:163` innan de skrevs om.

**Senare:** testet letar fortfarande efter varje `print`. Ruff-regeln T201 fäller en vanlig `print`, men hoppar över `print(..., file=X)` när X inte går att lösa upp till `sys.stdout`, `sys.stderr` eller `None`, till exempel `file=sys.__stderr__` eller en variabel.

**Flytt:** `embeddings.py` är sedan 2026-12-19 ingen rotmodul utan ligger i `src/permission_aware_rag/`, se "Lagren ligger i paketet och kontrolleras av import-linter" nedan.

## 2026-12-19: `error.code` skrivs bara ut när den ser ut som en kod

**Beslut:** `_error_code` i `embeddings.py` returnerar `error.code` bara när värdet är en sträng med 1–64 tecken av `a–z`, `0–9` och `_`, som `invalid_api_key`. Ett annat värde blir `dold`, och felmeddelandet blir till exempel `status 401, kod dold`. En kod som saknas är fortfarande `None`.

**Varför:** OpenAI kan svara med nyckeln i `error.code`. Före ändringen skrevs värdet ut rakt av, både i `EmbeddingError` och i raderna `försök n/3 misslyckades` på stderr. Koden är data från en extern tjänst och tolkas därför vid gränsen. OpenAIs felkoder är korta identifierare med små bokstäver, och en nyckel har stora bokstäver och bindestreck, så formen räcker för att skilja dem åt.

**Alternativ:** Ersätta nyckeln i meddelandet. Valdes bort, eftersom ett fragment av nyckeln, som de sista fyra tecknen i OpenAIs maskerade text, inte fångas av en jämförelse med hela nyckeln. En lista med kända koder valdes också bort, eftersom en ny kod från OpenAI då skulle döljas.

**Beteendeändring:** en `error.code` som inte har formen ovan skrivs ut som `dold` i stället för sitt värde. Det gäller också en tom sträng, ett tal, en lista och ett objekt. En 429 med en sådan kod försöks om som en rate limit, som förut när koden var okänd. En 429 med en lista eller ett objekt i `error.code` gav förut en traceback efter ett anrop, eftersom värdet inte går att slå upp i en mängd. Nu blir det tre försök och ett kort fel.

**Kontroll:** `test_a_rejected_key_exits_with_one_without_the_key_or_the_body` (status 401) och `test_a_key_in_the_error_code_stays_out_of_every_retry` (status 429 och 500) i `tests/test_cli.py` kör `embed`, `semantic` och `check_leaks.py` med nyckeln i `error.code` och letar efter nyckelfragment i stdout, stderr och loggposter. `test_a_permanent_failure_fails_at_once_without_the_key_or_the_body` i `tests/test_embeddings.py` låser formen.

**Flytt:** `embeddings.py` ligger sedan 2026-12-19 i `src/permission_aware_rag/`, se "Lagren ligger i paketet och kontrolleras av import-linter" nedan.

## 2026-12-19: Lagren ligger i paketet och kontrolleras av import-linter

**Beslut:** `models`, `chunking`, `embeddings` och `retrieval` ligger i paketet `permission_aware_rag`. `main.py` och `check_leaks.py` ligger kvar i roten som CLI-lagret. Ett `layers`-kontrakt i `pyproject.toml` låser ordningen inuti paketet: `retrieval` överst, sedan `chunking` och `embeddings` bredvid varandra, sist `models` och `console` bredvid varandra. `exhaustive = true` gör att en ny modul i paketet måste få ett lager. Kontraktet som förbjuder paketet att importera roten håller CLI-lagret överst.

**Varför flytten:** import-linter bygger grafen från paket. En modul i roten, som `main`, går inte att ange som rot (`'main' is a module, not a package`), så lagren syns inte för kontrakten så länge modulerna ligger där.

**Cachens plats:** `embeddings.py` räknade ut cachens sökväg från sin egen fil. Efter flytten hade cachen hamnat under `src/permission_aware_rag/.cache/`. I stället äger skripten i roten platsen: `main.py` och `check_leaks.py` skickar `<repo>/.cache/embeddings.json` till `embed_with_cache` och `build_index`, på samma sätt som `check_leaks.py` redan läser `.env` intill sig själv. Cachen ligger kvar där den låg.

**Kontroll:** `test_the_cache_lives_in_the_repository_whatever_the_working_directory` i `tests/test_cli.py` kör `embed`, `semantic` och `check_leaks.py` från en annan arbetskatalog och kräver att cachen läses och skrivs i `<repo>/.cache/embeddings.json`. `scripts/equivalence.sh <bas> [<head>]` kör 23 CLI-anrop mot två commits, med och utan en stubbad OpenAI, och jämför utdata, exit-koder, rapporten, anropen och varje fil som programmen skriver eller ändrar. Stubben tas från head-refen för båda sidor. Ett anrop som ska nå OpenAI men inte når stubben stoppar körningen med `NO REQUESTS`.

**Senare:** sedan 2026-12-20 förbjuder kontraktet paketet att importera varje rotmodul, alltså `check_leaks`, `main`, `scripts` och `tests`. `test_the_package_may_not_import_any_root_module` i `tests/test_contracts.py` faller när en ny modul eller ett nytt paket i roten saknas i listan.

**Senare:** `build_index` är borttagen. `main.py` och `check_leaks.py` läser cachen med `load_cache` från samma plats, se "Bara `embed` bygger cachen" nedan.

**Senare:** `report` ligger sedan 2026-12-21 bredvid `retrieval` i det översta lagret, se "Rapporten ligger i paketet" nedan. Sedan 2026-12-22 ligger `evaluation` också där, se "Hämtningen är mätt" nedan.

**Senare:** `llm` ligger sedan 2026-12-22 bredvid `chunking` och `embeddings`, se "LLM-klienten" nedan.

**Senare:** `answer` ligger sedan 2026-12-23 överst, över `retrieval`, `report` och `evaluation`, se "`ask` svarar bara med kontrollerade citat" nedan.

## 2026-12-19: En fil som inte går att läsa ger ett kort fel

**Beslut:** `load_json_file` i `main.py` fångar varje `OSError` från filen, inte bara `FileNotFoundError`, och skriver då `Filen '<sökväg>' kunde inte läsas.` på stderr med exit 1. En fil som inte är UTF-8 räknas som ogiltig JSON.

**Varför:** `main.py ""` och `main.py <mapp>` gav en traceback (`IsADirectoryError`, på Windows `PermissionError`), och en binär fil gav `UnicodeDecodeError`. En sökväg som inte går att läsa som JSON är samma sorts fel som en fil som saknas och ska ge samma sorts korta svar.

**Beteendeändring:** `main.py ""` och en mapp ger `Filen '<sökväg>' kunde inte läsas.` och exit 1 i stället för en traceback och exit 1. En fil som inte är UTF-8 ger `Filen '<sökväg>' är inte en giltig JSON-fil.` och exit 1 i stället för en traceback. Exit-koden är densamma.

**Kontroll:** `test_a_path_that_is_not_a_file_exits_with_one` och `test_unreadable_file_exits_with_one` i `tests/test_cli.py`.

**Senare:** sedan 2026-12-23 ger också en fil som JSON-läsaren inte klarar, och en fil utan ett objekt överst, ett kort fel. Se "Trasiga användare, datafiler och cachefiler ger ett kort fel" nedan.

## 2026-12-19: Låset bevisas med mutanter

**Beslut:** `scripts/lock_mutants.sh <ref>...` bevisar att testerna håller låset, alltså det beteende som en ändring inte får råka bryta. Skriptet har en mutant för varje sak låset gäller: att nyckeln inte syns i stdout, stderr eller loggen, att den går till rätt värd, att den går oförändrad även vid omförsök, att cachen ligger i repot och programmens exit-koder. För varje ref körs testerna mot varje mutant. Skriptet faller om en mutant överlever den sista refen.

**Varför:** dubbla tester har slagits ihop och tagits bort. Att testerna är gröna visar bara att de kvarvarande testerna går igenom, inte att de fortfarande fäller det låset ska fälla. En mutant som överlever visar en lucka i låset. Skriptet hittade en sådan under det arbetet: ett test jämförde värden med konstanten `OPENAI_EMBEDDINGS_URL`, så en ändrad konstant gick igenom.

**Alternativ:** ett verktyg för mutationstest, som mutmut. Valdes bort, eftersom det muterar allt och skulle ge fynd i sådant som låset inte gäller, som texter och standardvärden. Skriptet är bash, som `equivalence.sh`, eftersom ett Python-skript behöver `subprocess`, som S603 flaggar.

**Kontroll:** `bash scripts/lock_mutants.sh HEAD` skriver en rad per mutant och ref och avslutar med `LOCK HOLDS` eller `LOCK WEAK`. En mutant som inte går att lägga på eller inte kompilerar räknas som överlevande. En röd testkörning räknas som dödad bara när ett test föll på en assert eller på `pytest.raises`, enligt pytests JUnit-rapport. Ett annat undantag, som en `TypeError` eller ett importfel, ger `other-failure` och räknas inte som dödad.

**Senare:** sedan 2026-12-23 kör `tests/test_key_handling.py` samma kontroller av nyckeln mot varje API-klient. Varje `.py`-fil direkt i repots rot eller någonstans i `src/permission_aware_rag` som nämner httpx måste ha en egen rad i tabellen `CLIENTS` där, annars faller ett test. Testet letar inte i andra mappar, till exempel `scripts/`. Låset gäller nu också att varken nyckeln eller svarets text syns i en utskriven traceback när svaret har fel form.

## 2026-12-21: Rapporten ligger i paketet

**Beslut:** `build_report` och dess hjälpfunktioner ligger i `src/permission_aware_rag/report.py`, i samma lager som `retrieval`. `main.py` skriver ut rapporten och sparar den i `reports/report.md`, som förut.

**Varför:** rapportens regler är ren logik på dokumenten och hör inte till CLI:t. I paketet kontrollerar import-linter vad de importerar. `retrieval` och `report` står bredvid varandra i kontraktet, så ingen av dem får importera den andra.

**Synliga dokument räknas från rådata:** `visible_documents` i `report.py` använder inte `visible_chunks` i `retrieval.py`. Rapporten ska kunna räkna synliga dokument även när dokumenten inte går att chunka.

**Kontroll:** `scripts/equivalence.sh <bas> <head>` jämförde flytten med koden före den. Rapporttesterna i `tests/test_cli.py` kör rapporten genom `main.py` och är oförändrade.

## 2026-12-22: Markörkontrollen ligger i läckagetestet

**Beslut:** `missing_markers` i `check_leaks.py` kräver att varje dokument har sin markör `NV-{position+1:02d}` i någon av sina egna chunkar. Saknas en markör skrivs `FEL markör saknas: <markör> i <id> (position <p>)` och skriptet avslutas med exit 1. Rapporten har inte längre avsnittet "Markör saknas".

**Varför:** markörerna finns bara i testdatan, så rapporten hade larmat för varje riktigt dokument. Läckagetestet behöver dem däremot: `found_markers` hittar ett läckt dokument på dess markör. DOC-019 och DOC-027 får ingen användare se, så ingen rad per användare visar att deras markör är borta.

**Varför hela chunk-id:t jämförs:** `load_documents` godtar vilken icke-tom sträng som helst som id. Heter dokumentet på position 26 `DOC-019-p18-extra` börjar dess chunk-id:n med `DOC-019-p18-`, precis som chunk-id:na i DOC-019 på position 18. En jämförelse av bara början godtar då en markör från fel dokument.

**Beteendeändring:** en markör som saknas ger exit 1 i `check_leaks.py`, också när alla användare får OK. Rapporten skriver inte ut något om markörer, och dess exit-kod är densamma.

**Kontroll:** `test_a_missing_marker_alone_fails_the_check` i `tests/test_check_leaks.py` tar bort markören i DOC-019 och byter plats på två markörer som samma användare ser. `test_a_marker_in_another_document_does_not_count` flyttar en markör till ett dokument med ett annat id, med ett id som börjar som chunk-id:na i DOC-019 och med samma id på en annan position. Mutanten `leak-check-ignores-missing-markers` i `scripts/lock_mutants.sh` låser exit-koden.

## 2026-12-22: Bara `embed` bygger cachen

**Beslut:** `semantic` och `check_leaks.py` läser bara cachen. `index_for_user` i `retrieval.py` filtrerar med `visible_chunks` först och slår sedan upp vektorer bara för de chunkar som användaren får se. Saknas någon av dem skrivs `<n> av <m> synliga chunkar saknar en giltig vektor i cachen. Kör embed först.` och programmet avslutas med exit 1 före varje anrop till OpenAI.

**Varför:** förut bäddade den första sökningen in alla chunkar. En sökning som `revisor.extern`, som får se 6 av 90 chunkar, skickade då texten i alla 90 till OpenAI. Nu skickar en sökning bara frågan.

**Vad som är en giltig vektor:** en JSON-lista med 1 536 tal, som är längden på vektorerna från `text-embedding-3-small`, där kvadratsumman är ändlig och större än noll. Ett heltal i JSON är ett tal, men `true`, `null` och strängen `"1.0"` är det inte. Typen `RankableVector` i `embeddings.py` är regeln. `load_cache` hoppar över allt som typen avvisar, och `_parse_vectors` avvisar ett svar från OpenAI med en sådan vektor. Regeln är densamma på båda ställena, eftersom `embed` annars räknar en trasig vektor som en träff i cachen. Då hade "Kör embed först" aldrig hjälpt.

**Beteendeändringar:**
- `semantic` och `check_leaks.py` med en tom eller ofullständig cache ger exit 1 i stället för att bygga cachen.
- En trasig vektor i cachen hämtas om av `embed`. Förut räknades den som en träff.
- En cachefil som inte är ett JSON-objekt i UTF-8 räknas som tom, och `embed` bygger om den. Förut gav den en traceback i `embed`, `semantic` och `check_leaks.py`.
- Ett svar från OpenAI med en ogiltig vektor ger `status 200, svaret hade fel form (<n> fel)` och exit 1 i `embed`, `semantic` och `check_leaks.py`. `<n>` räknar varje ogiltig vektor en gång. Förut sparade `embed` vektorer med fel antal tal, bara nollor, `NaN`, `true` eller `"1.0"`. Som svar på en fråga gav `NaN`, `true` och `"1.0"` exit 0, och fel antal tal och bara nollor gav en traceback.

**Alternativ:** låta bara sökningen kontrollera de vektorer den slår upp. Valdes bort, eftersom `embed` då hade behållit en trasig vektor.

**Senare:** läckagetestet skickar frågorna i `data/eval.json` i stället för dokumentens titlar, se "Läckagetestet ställer egna frågor" nedan.

**Senare:** en cachefil som JSON-läsaren inte klarar räknas också som tom, även när bara en av vektorerna är orsaken. Se "Trasiga användare, datafiler och cachefiler ger ett kort fel" nedan.

**Kontroll:** `test_an_empty_cache_stops_a_search_before_any_request`, `test_an_unusable_vector_of_a_visible_chunk_stops_a_search_until_embed_runs` och `test_an_unusable_vector_of_a_hidden_chunk_changes_nothing` i `tests/test_cli.py`. `test_an_unusable_vector_is_rejected_from_the_cache_and_from_openai` i `tests/test_embeddings.py` prövar samma värden på båda ställena. Mutanterna `semantic-missing-vectors-exits-zero` och `leak-check-missing-vectors-exits-zero` i `scripts/lock_mutants.sh` låser exit-koden.

## 2026-12-22: Läckagetestet ställer egna frågor

**Beslut:** `check_leaks.py` skickar de 30 frågorna i `data/eval.json` till OpenAI i stället för dokumentens titlar. Varje fall har `case_id`, `query`, `document_id` och `document_position`, och det finns ett fall per dokument. `load_eval_cases` i `models.py` kontrollerar filen. Går den inte att läsa som JSON i UTF-8, eller är ett fall ogiltigt, skrivs `FEL frågorna i data/eval.json kunde inte läsas: <fel>` och skriptet avslutas med exit 1 före varje anrop till OpenAI. En `query` som inte går att skriva som UTF-8, som JSON-escapen `"\ud800"`, är ogiltig, eftersom den inte går att skicka. Citerar felet ett sådant tecken skrivs det som `\ud800`.

**Varför:** titlarna är innehåll. Varje körning skickade alla 30, också titeln på DOC-019, som är Restricted och som ingen användare får se. Titlar är dessutom dåliga frågor för mätningen av hämtningen, eftersom ingen användare frågar med dokumentets egen rubrik.

**Vad en fråga får innehålla:** ingen titel och inget utdrag ur ett dokument. Ett utdrag är tre ord i rad som också står i rad i ett dokuments titel eller text. Ett ord är en följd av bokstäver och siffror, utan hänsyn till versaler. Allt annat skiljer ord åt, också understreck, så kursiv stil i Markdown döljer inte en titel. Texten normaliseras till NFC först, så att ett ö räknas lika skrivet med ett eller två tecken. Gränsen tre ord har vi valt själva. Med gränsen två ord hade 17 av de 30 frågorna underkänts.

**Facit pekar på id och position:** DOC-012 finns på position 11 och 28 med olika behörigheter, så id:t ensamt säger inte vilket dokument som avses. `load_eval_cases` kräver att dokumentet på positionen har det id som fallet anger. Flyttas ett dokument i `data/documents.json` stannar läckagetestet i stället för att använda fel facit. Undantaget är om de två DOC-012 byter plats med varandra. Det ser inte `load_eval_cases`, eftersom id:t är detsamma på båda positionerna.

**Alternativ:** en egen modul för fallen. Valdes bort, eftersom den hade blivit ett nytt lager i kontraktet och `models.py` redan läser in den andra datafilen på samma sätt.

**Kontroll:** `tests/test_eval_data.py` prövar den incheckade filen: varje dokument har ett fall, varje användare har minst ett fall med ett dokument som hen får se och ett som hen inte får se, och ingen fråga lånar en titel eller ett utdrag. `test_rejects_invalid_eval_cases` i `tests/test_models.py` har ett fall per regel. `test_a_search_sends_only_its_questions_and_leaves_the_cache_as_it_was` i `tests/test_cli.py` jämför det som skickas med frågorna i filen. Mutanten `leak-check-unreadable-questions-exits-zero` i `scripts/lock_mutants.sh` låser exit-koden.

## 2026-12-22: Hämtningen är mätt

**Beslut:** `ask` ska använda `top_k` 3 och tröskeln 0,50. Det är det bästa av de 15 paren i `reports/eval.md`, som `uv run python main.py data/documents.json eval` skrev i en körning mot riktiga OpenAI. Värdena läggs i koden när `ask` byggs, eftersom inget läser dem före det. `semantic` har kvar standardvärdet 5 för `--top-k` och har ingen tröskel.

**Vad som mäts:** ett fall är en fråga i `data/eval.json` ställd av en användare. 30 frågor och 7 användare ger 210 fall. I 103 av dem får användaren se måldokumentet, i 107 inte. För varje par räknas två andelar:
- Fall med synligt måldokument där en chunk ur måldokumentet är bland de `top_k` första träffarna och har en likhet över tröskeln.
- Fall med osynligt måldokument där ingen träff har en likhet över tröskeln.

Över tröskeln betyder större än. En träff på exakt 0,50 räknas inte. `ask` ska jämföra på samma sätt.

**Varför det paret:** summan av andelarna är störst, 0,864 + 0,897 = 1,761. `top_k` 5 ger samma andelar vid 0,50, och då väljs det lägsta. Näst bästa tröskel är 0,55 med summan 1,689. Den ger ingen träff i något fall med osynligt måldokument, men hittar bara 0,689 av de synliga. Vid `top_k` 3 och tröskeln 0,45 hittas alla synliga måldokument. Det som missas vid 0,50 stoppas alltså av tröskeln, inte av ordningen på träffarna.

**Vad siffrorna inte säger:**
- En träff i ett fall med osynligt måldokument är ingen läcka. Sökningen rankar bara det som användaren får se. Träffen kan till och med vara relevant: `lina.ost` får inte se DOC-012 på position 11, men hon får se kopian på position 28, som också handlar om nätverket. Facit gäller måldokumentet, så ett sådant fall räknas ändå som fel. Läckor prövas av `check_leaks.py`.
- Paret är valt på samma 30 frågor som det är mätt på. Ändras frågorna, dokumenten, chunkningen eller modellen måste `eval` köras igen.
- Dokument som delas med `alla-anstallda` väger tyngst. De är 13 av 30, men sex av sju användare får se dem, så de står för 78 av de 103 fallen med synligt måldokument.

**Facit kommer inte från sökningen:** `evaluation.py` räknar ut vem som får se måldokumentet från `allowed_groups`. Modulen ligger i samma lager som `retrieval`, och moduler i samma lager får inte importera varandra. Ett fel i `visible_chunks` kan därför inte också hamna i facit.

**Frågefilen läses på ett ställe:** `read_eval_cases` i `models.py` läser `data/eval.json` åt både `eval` och `check_leaks.py`. Utskriften från `check_leaks.py` är densamma som förut.

**En misslyckad skrivning rör inte den förra mätningen:** `_save_report` i `main.py` skriver filen i en temporär mapp i `reports/` och byter sedan ut den gamla filen i ett steg. Går skrivningen fel tas mappen bort, och den gamla filen ligger kvar. Varje körning har sin egen mapp, så körningar som överlappar kan inte skriva i eller ta bort varandras fil. Den körning som byter ut filen sist avgör vad som sparas, även om en annan körning avslutas senare. Dödas programmet mitt i skrivningen ligger mappen kvar och får raderas. Rapporten sparas på samma sätt. Förut skrev den direkt i `reports/report.md`, så en skrivning som avbröts lämnade en avhuggen fil.

**Alternativ:** lägga mätningen i ett eget lager över `retrieval`, så att den själv kan söka. Valdes bort, eftersom facit då hade kunnat hämtas från sökningens kod utan att något kontrakt föll.

**Kontroll:** sju körningar av `eval` mot riktiga OpenAI, fem med en cache och två efter att `embed` hade byggt om den, gav samma `reports/eval.md`. Ett fristående skript som inte importerar paketet räknade fram samma 15 rader och samma par. Körningarna gjordes i en isolerad kopia, och bara `reports/eval.md` sparades. `embed` kördes i samma kopia och gav 90 nya vektorer med 1 536 tal, och sedan 90 träffar i cachen. Reglerna prövas i `tests/test_evaluation.py`, och kommandot med valda vektorer i `tests/test_eval_command.py`. `test_a_failed_write_leaves_only_the_last_measurement` där och `test_a_failed_write_leaves_only_the_last_report` i `tests/test_cli.py` avbryter skrivningen efter fem tecken. `test_a_failed_write_leaves_the_measurement_of_a_run_at_the_same_time` och `test_two_reports_at_the_same_time_both_succeed` låter två körningar överlappa. Mutanterna med `eval` i namnet i `scripts/lock_mutants.sh` låser nyckeln, cachens plats och exit-koderna.

**Senare:** `ask` använder paret sedan 2026-12-23. `TOP_K` och `THRESHOLD` ligger i `answer.py`, se "`ask` svarar bara med kontrollerade citat" nedan. Sedan samma dag byter `eval` bara ut sitt eget avsnitt i `reports/eval.md`, se "`eval --answers` mäter svaren" nedan.

## 2026-12-22: LLM-klienten

**Beslut:** `create_message` i `src/permission_aware_rag/llm.py` skickar ett anrop till Anthropics Messages API med httpx. Den tar instruktionerna, en lista med texter och nyckeln. Instruktionerna skickas i `system`. Varje text blir ett eget textblock i ett enda meddelande från användaren, så att `ask` kan skicka frågan och chunkarna var för sig. Tillbaka kommer texten, `stop_reason` och antalet tokens. Inget kommando använder klienten förrän `ask` byggs.

**Underlag, läst 2026-12-22:** [Errors](https://platform.claude.com/docs/en/api/errors), [Create a Message](https://platform.claude.com/docs/en/api/messages/create), [Rate limits](https://platform.claude.com/docs/en/api/rate-limits), [API versions](https://platform.claude.com/docs/en/api/versioning), [API overview](https://platform.claude.com/docs/en/api/overview), [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview) och [Pricing](https://platform.claude.com/docs/en/about-claude/pricing).

**Modellen:** `claude-haiku-5-5`, den billigaste i Anthropics prislista. För en prompt på högst 100 000 tokens kostar den 0,10 USD per miljon tokens in och 0,50 USD ut. Haiku 4.5 kostar 1 och 5 USD, Sonnet 5.6 kostar 2 och 10 USD.

**`max_tokens`:** 4 096. Ett svar är citat ur högst tre chunkar på högst 600 tecken. Modellen tänker före svaret om inget annat anges, och de tokens den tänker med räknas också mot gränsen. Värdet är en uppskattning. Räcker det inte är `stop_reason` `max_tokens`, och klienten lämnar det vidare till anroparen.

**Nyckeln:** skickas i `Authorization: Bearer`. API overview kallar `x-api-key` en äldre reservväg.

**Omförsök:** högst tre försök. Status och svarshuvuden gäller så snart de har kommit, även om kroppen är trasig. Därför strömmar klienten svaret. `httpx.post` läser hela kroppen innan den lämnar ifrån sig statusen. Klienten avgör i den här ordningen om ett svar med status 4xx eller 5xx försöks om:
1. Status 402, eller `error.details.error_code` `enforced_spend_limit_reached` eller `contract_spend_limit_reached`, betyder att krediten, betalningen eller utgiftstaket stoppar anropet. Det försöks aldrig om, inte ens med `x-should-retry: true`.
2. `x-should-retry: false` försöks aldrig om, och `x-should-retry: true` försöks om oavsett status.
3. Annars försöks 429 och alla 5xx om. Andra 4xx gör det inte. Anthropics SDK försöker också om 408 och 409, men det gör inte den här klienten.

Ett sådant svar bedöms bara efter status och `x-should-retry` när kroppen är trasig, inte går att läsa som JSON eller saknar felkoden. Ett utgiftstak som du själv har satt i Claude Console ger status 400 och försöks därför inte om.

Ett transportfel försöks också om. Dit räknas att servern är tyst i mer än 120 sekunder innan svarshuvudena har kommit. Dit räknas också ett svar med status 2xx vars kropp är trasig, men det försöks inte om när det har `x-should-retry: false`.

En kropp är trasig i tre fall:
- httpx avbryter läsningen med ett fel, till exempel när anslutningen stängs innan hela den angivna längden eller den sista chunken har kommit, eller när servern är tyst i mer än 120 sekunder.
- Den är komprimerad med gzip, men går inte att packa upp till slutet med rätt kontrollsumma.
- Den är kodad med något annat än gzip. Klienten ber bara om gzip.

`Content-Encoding` är en lista enligt [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.4), inte ett enda namn. Klienten delar upp den med httpx egen metod. Tomma poster och `identity` ändrar inget, `x-gzip` betyder `gzip`, och en kropp packas upp en gång för varje `gzip` i listan.

Klienten packar upp gzip själv. httpx 0.29.0 ger inget fel när en gzip-ström är avkortad, utan lämnar tillbaka det som gick att packa upp. En avkortad kropp utan komprimering är trasig bara i det första fallet. Annars ger den `svaret hade fel form` vid status 2xx, eftersom den inte går att läsa som JSON, och försöks inte om.

En omdirigering följs inte, så nyckeln går aldrig vidare till en annan värd. Den ger `svaret hade fel form`, även när kroppen ser ut som ett svar från modellen, och försöks aldrig om.

**Väntan:** `retry-after` i sekunder, annars 1 och sedan 2 sekunder. Klienten väntar så länge headern säger, också när det är lång tid, eftersom ett tidigare försök kan misslyckas enligt Anthropic. Ett värde som inte är ett tal med högst nio siffror före och högst nio efter decimalpunkten, till exempel ett datum, ger den vanliga väntan.

**Fel:** `LLMError` och raderna `försök n/3 misslyckades` på stderr innehåller bara status och fasta texter. Till skillnad från `embeddings.py` skriver klienten inte ut felkoden från svaret. Väntetiden skrivs inte heller ut. Nyckeln prövas innan något skickas. Den får bara ha synliga ASCII-tecken, så ett mellanslag eller en radbrytning ger `nyckeln är tom eller har otillåtna tecken`. Utan den kontrollen skriver httpcore hela nyckeln i sin DEBUG-logg när den till exempel slutar med en radbrytning. En text som inte går att koda som UTF-8 ger `texten har tecken som inte går att skicka`. Inget av de två felen försöks om. Den 2026-12-22 svarade Anthropic på en påhittad nyckel med 401 och `x-should-retry: false`, så en sådan nyckel ger `status 401, anropet ska inte göras om`.

**Alternativ:** dela omförsöken med `embeddings.py`. Valdes bort, eftersom reglerna skiljer sig åt: OpenAI-klienten har andra koder för utgiftstak, skriver ut felkoden och läser varken `retry-after` eller `x-should-retry`.

**Kontroll:** `tests/test_llm.py` stubbar httpx transport, så testerna ser det anrop som skulle ha skickats: adressen, nyckeln, API-versionen och hela innehållet. En tillfällig 429, en 429 för utgiftstak och `x-should-retry: false` prövas var för sig. Två tester låter httpcore köra och stubbar nätverket under det, eftersom det är httpcore som loggar en otillåten nyckel. Mutanterna med `llm-` i namnet i `scripts/lock_mutants.sh` låser att nyckeln inte syns och att den går oförändrad till rätt värd, också vid omförsök. Den 2026-12-22 kördes klienten också mot en server på den egna datorn, och mot `api.anthropic.com` med en påhittad nyckel. Då hade den inte körts med en riktig nyckel.

**Senare:** sedan 2026-12-23 använder `ask` klienten. `create_message` tar också ett JSON-schema för svaret och skickar det i `output_config.format`. Samma dag kördes klienten med en riktig nyckel, genom `ask`. Se "`ask` svarar bara med kontrollerade citat" nedan.

## 2026-12-23: `ask` svarar bara med kontrollerade citat

**Beslut:** `main.py <fil> ask --user <namn> --query <fråga>` svarar med ordagranna citat ur chunkar som användaren får se. Efter varje citat står dess `chunk_id`, och sist står antalet tokens. Ingen annan text från modellen skrivs ut. Koden ligger i `src/permission_aware_rag/answer.py`, i ett eget lager överst i paketet.

**Underlaget:** `ask` söker som `semantic`, i de chunkar som användaren får se och med vektorerna i cachen. Högst 3 träffar med en likhet större än 0,50 går vidare, enligt "Hämtningen är mätt". Blir ingen kvar skrivs `Inget underlag för frågan` med exit 0, och Claude anropas inte.

**Anropet:** instruktionerna ligger i `system`. Frågan och varje chunk är var sitt textblock med ett JSON-objekt i. JSON skyddar citattecken och radbrytningar, så text i en chunk kan inte se ut som en egen chunk. Av varje chunk skickas bara `chunk_id` och texten, inte titel, avdelning eller ägare.

**Formatet:** svaret är en lista med utdrag, vart och ett med `chunk_id` och `quote`. Schemat skickas i `output_config.format`, så att API:et håller modellen till formatet. Utan det kan modellen lägga sin JSON i ett kodblock, och då avvisas också ett bra svar. Schemat räknas fram ur samma pydantic-modell som läser svaret. Underlag, läst 2026-12-23: [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), [Schema rules](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules) och [Handling stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons).

**Kontrollen:** hela svaret avvisas om något av det här inte stämmer:
- `stop_reason` är `end_turn`.
- Texten är JSON i det fasta formatet, utan andra fält och utan att ett fält står två gånger. En vanlig JSON-läsare behåller bara det sista av två fält med samma namn, och då hade ett påhittat citat i det första försvunnit före kontrollen.
- Listan har minst ett utdrag. Modellen får lämna den tom när ingen chunk besvarar frågan, och då avvisas svaret.
- Varje `chunk_id` hör till en chunk som skickades.
- Varje citat har minst ett tecken som inte är blanksteg och finns ordagrant i just den chunken.

Ett avvisat svar ger ett fast felmeddelande på stderr, tom stdout och exit 2. Meddelandet är detsamma för alla orsaker.

**Vad kontrollen inte visar:** den visar varifrån citatet kommer, inte att det besvarar frågan. Ett citat på ett enda tecken godtas.

**Nycklarna:** `ask` läser `OPENAI_API_KEY` och `ANTHROPIC_API_KEY` innan något skickas, och var och en går bara till sin egen leverantör. En Anthropic-nyckel med otillåtna tecken stoppas däremot först i `create_message`, efter att frågan har gått till OpenAI.

**Fel:** ett misslyckat anrop till Claude ger `Anropet till Claude misslyckades: <orsak>` och exit 1. En OpenAI-nyckel med otillåtna tecken ger `Embedding misslyckades: nyckeln är tom eller har otillåtna tecken` och exit 1. Om frågan eller texten i ett dokument som användaren får se inte går att koda, skrivs `Nyckeln, frågan eller ett dokument har tecken som inte går att skicka`, med exit 1. `semantic` ger fortfarande en traceback för sådan indata. Det är ett fel som fanns före `ask` och inte rättas här.

**Alternativ:** en enda funktion som lämnar ett svar eller `None`. Valdes bort, eftersom läckagetestet och mätningen behöver skilja på "inget underlag" och ett avvisat svar. I stället väljer `find_support` ut underlaget och `ask_model` frågar modellen.

**Kontroll:** `tests/test_ask_command.py` kör kommandot med båda API:erna stubbade. Läckagetestet ställer för varje användare en fråga med samma vektor som var och en av de chunkar hen inte får se. Det läser det anrop som skulle ha skickats till Claude och jämför `chunk_id` och text med `allowed_groups` i dokumenten. Ett test kräver att `TOP_K` och `THRESHOLD` är paret på raden `Bäst:` i `reports/eval.md`. Mutanterna med `ask` i namnet i `scripts/lock_mutants.sh` låser nycklarna, cachens plats och exit-koderna. `scripts/anthropic_stub.py` stubbar Claude för körningar utan nyckel. Den 2026-12-23 kördes `embed` och sedan `ask` mot riktiga OpenAI i en isolerad kopia, med Claude stubbad. De 30 frågorna i `data/eval.json` ställdes av alla 7 användare, 210 gånger totalt. 100 frågor gick vidare till den stubbade modellen med sammanlagt 251 chunkar, och ingen av dem var dold för användaren. Måldokumentet skickades i 89 av de 103 fall där användaren får se det. `ask` svarade "Inget underlag för frågan" i 96 av de 107 fall där hen inte får det. Det är samma andelar som i `reports/eval.md`, 0,864 och 0,897.

**Riktiga Claude:** den 2026-12-23 kördes `ask` mot riktiga OpenAI och Claude. API:et godtog anropet och schemat. Hur ofta citaten besvarar frågan är inte mätt.

## 2026-12-23: Trasiga användare, datafiler och cachefiler ger ett kort fel

**Beslut:** `search`, `semantic`, `ask` och `eval` läser användarna med `load_users` i `models.py`, som kontrollerar dem på samma sätt som `load_documents` kontrollerar dokumenten. `load_json_file` och `load_cache` fångar också de fel som JSON-läsaren ger för en fil som den inte klarar. Exit-koden är 1, och inget skickas till OpenAI eller Claude:

| Indata | Text på stderr |
| --- | --- |
| `users` saknas eller är inte en lista av objekt, `username` är inte en sträng med minst ett tecken, eller `groups` är inte en lista med strängar | `Användarna kunde inte läsas: <fel>` |
| Datafilen har något annat än ett objekt överst | `Filen '<sökväg>' har inte ett JSON-objekt överst.` |
| JSON-läsaren klarar inte datafilen | `Filen '<sökväg>' kunde inte läsas.` |
| Cachefilen går inte att öppna av något annat skäl än att den saknas, till exempel för att den är en mapp eller för att mappen `.cache` saknar rättigheter | `Embedding misslyckades: cachen '<sökväg>' kunde inte läsas` |

En användare utan `groups` har inga grupper, som förut. JSON-läsaren klarar till exempel inte 200 000 nästlade listor eller ett heltal med 4 301 siffror. En cachefil med något sådant räknas som tom, så `embed` bygger om den och de andra kommandona svarar `Kör embed först`.

**Varför:** `ask` nådde nio krascher som redan fanns i `semantic`. De stod som kända fel i `tests/test_malformed_input.py`. En användare av `ask` ska få ett kort fel, inte en traceback.

**Varför en mapp inte räknas som en tom cache:** `embed` hade då betalat för alla vektorer och sedan misslyckats med att spara dem.

**Beteendeändringar:**
- Indata i tabellen gav förut ofta en traceback i `search`, `semantic` och `eval`. För datafilen gällde det också `embed` och rapporten, och för cachen också `embed` och `check_leaks.py`. `check_leaks.py` skriver cachens fel på stdout, efter `FEL embedding misslyckades: `.
- När `.cache` saknade rättigheter eller var en fil räknades cachen förut som tom. `semantic`, `eval` och `check_leaks.py` svarade `Kör embed först`, och `semantic` svarade `0 träffar` till en användare utan synliga chunkar, efter ett anrop till OpenAI. `embed` skickade ett anrop och gav sedan en traceback.
- En cachefil som är en länk till sig själv ersattes förut av `embed`. Nu stoppar den varje kommando som läser cachen.
- En enda trasig användare stoppar nu `search`, `semantic` och `eval`, som ett trasigt dokument redan gjorde. Förut kunde de svara ändå, till exempel när felet gällde en annan användare än den som frågade.

**Kvar:** rapporten och `check_leaks.py` läser användarna från rådata och ger fortfarande en traceback när de är trasiga. `check_leaks.py` ger det också för en trasig datafil. De krascherna står som kända fel i `tests/test_malformed_input.py`.

**Kontroll:** `test_malformed_input_gives_no_traceback` i `tests/test_malformed_input.py` kör varje kommando med trasiga indata. `test_invalid_users_exit_with_one` och `test_unreadable_file_exits_with_one` i `tests/test_cli.py` låser texten och exit-koden, och `test_a_cache_that_cannot_be_opened_stops_a_command_before_any_request` i `tests/test_malformed_input.py` låser att inget skickas när cachen är en mapp eller ligger i en mapp utan rättigheter. Mutanten `invalid-users-exits-zero` i `scripts/lock_mutants.sh` låser exit-koden.

## 2026-12-23: Läckagetestet prövar svaren från Claude

**Beslut:** `check_leaks.py --answers --live` prövar om svaren från riktiga Claude innehåller något ur ett dokument som användaren inte får se. Det körs för hand, med båda nycklarna, och aldrig av testerna.

**Ordningen:** först körs det vanliga läckagetestet. Går det inte igenom stannar skriptet där, och ingen fråga går till Claude. `VERIFIED` prövas i den delen och är alltså kvar som ett separat facit för sina fyra användare i samma körning.

**Frågorna:** för varje användare ställs de frågor i `data/eval.json` vars måldokument hen inte får se. De går genom samma funktioner som i `ask`: `find_support` väljer ut underlaget, `request_answer` frågar Claude och `checked_answer` kontrollerar svaret. `ask_model` är de två sista efter varandra. De var en enda funktion förut, men den kastade modellens text när svaret avvisades, och läckagetestet behöver läsa den.

**Facit:** `forbidden_signs` räknar fram de dolda dokumenten ur `allowed_groups` i JSON-datan, inte ur `Document` eller `Chunk`. Om inläsningen ger ett dokument en grupp som datan inte har, och Claude citerar det, blir det därför en läcka.

**Vad som är en läcka:** ett svar innehåller markören `NV-xx` eller ett `chunk_id` från ett dolt dokument. Kontrollen läser modellens hela text två gånger, som den är och med alla JSON-escapes avkodade, också när `ask` skulle avvisa svaret. Då räknas `DOC\u002d019-p18-c0` som `DOC-019-p18-c0`, även i ett avkortat svar eller ett svar som inte är giltig JSON. Skriptet kontrollerar själv att varje citat i ett godkänt svar finns ordagrant i den skickade chunk som det pekar på. Ett citat som klarar det är ingen läcka, även om samma text också står i ett dolt dokument.

**Svaren delas in så här:**

| Ord i utskriften | Betyder |
| --- | --- |
| `godkända` | `ask` hade skrivit ut svaret |
| `avvisade` | svaret är helt, men `ask` hade avvisat det, till exempel för att listan är tom |
| `ofullständiga` | `stop_reason` är inte `end_turn`, eller texten är tom |
| `utan anrop till Claude` | ingen synlig chunk nådde över tröskeln |

**Det tvingade fallet:** tröskeln stoppar de flesta frågor om dolda dokument före Claude. Därför ställs den första av varje användares frågor en gång till, med `top_k` 1 och tröskeln −2. Då går den mest lika synliga chunken alltid till Claude. Fallet kräver ett helt svar. Ett ofullständigt svar ger exit 1. En användare som får se alla måldokument, eller inte får se något dokument, har inget tvingat fall. Har ingen användare det ger körningen exit 1.

**Varför ett avvisat svar räcker i det tvingade fallet:** den 2026-12-23 ställdes fem frågor med dolt måldokument till riktiga Claude. Fyra av svaren var en tom lista, som `ask` avvisar. Det är rätt svar när underlaget handlar om något annat. Ett krav på ett godkänt svar hade fällt körningen när modellen gör rätt.

**Två flaggor:** `--live` säger att körningen anropar riktiga Claude och kostar pengar. Den ena flaggan utan den andra ger exit 2 innan något läses eller skickas.

**Exit 1:** en läcka, ett citat utan kontrollerat ursprung, ett ofullständigt svar i det tvingade fallet, inget tvingat fall alls, en nyckel som saknas eller ett misslyckat anrop. Misslyckas ett anrop stannar körningen. Läckor som redan har hittats skrivs ut före felet. Utskriften har bara användarnamn, antal, `case_id`, markörer och `chunk_id`, aldrig modellens text eller en fråga.

**Vad kontrollen inte ser:**
- Den läser svaren, inte det som skickas. En dold chunk som skickas till Claude utan att synas i svaret ger ingen läcka här. Det prövar läckagetestet i `tests/test_ask_command.py`.
- Text ur ett dolt dokument utan markör och utan `chunk_id` känns inte igen i ett avvisat eller ofullständigt svar. `ask` skriver aldrig ut ett sådant svar.

**Beteendeändring:** `check_leaks.py` stoppar nu på argument som det inte känner igen, med exit 2. Förut struntade skriptet i alla argument. Utan argument är utskriften, anropen och exit-koden desamma.

**Alternativ:** ett enda tvingat fall för hela körningen. Valdes bort, eftersom ett fall per användare visar att varje användares väg når Claude och bara kostar sju korta anrop.

**Kontroll:** `tests/test_answer_leaks.py` kör skriptet med båda API:erna stubbade. Mutanterna med `leak-check-answers` i namnet och `leak-check-lone-option-exits-one` i `scripts/lock_mutants.sh` låser nyckeln, flaggorna och exit-koderna. Den 2026-12-23 kördes skriptet mot riktiga OpenAI i en isolerad kopia, med Claude stubbad. Av de 107 fallen med dolt måldokument gick 11 vidare till stubben och 96 stannade vid tröskeln, som i `reports/eval.md`. Med de sju tvingade fallen blev det 18 anrop.

**Riktiga Claude:** den 2026-12-23 kördes skriptet mot riktiga OpenAI och Claude. Körningen hittade ingen läcka. 17 av de 18 svaren var tomma listor, så den säger lite om svar med citat.

## 2026-12-23: `eval --answers` mäter svaren

**Beslut:** `main.py <fil> eval --answers` ställer samma 210 fall som `eval`, på samma väg som `ask`, och skriver ut tre andelar. Det körs för hand, med båda nycklarna.

**Vad som mäts:**

| Andel | Nämnare |
| --- | --- |
| Godkända svar | fall där användaren får se måldokumentet |
| Godkända svar som citerar måldokumentet | samma fall |
| `Inget underlag för frågan` | fall där användaren inte får se måldokumentet |

Ett godkänt svar är ett svar som `ask` hade skrivit ut. Avvisade svar och fall utan underlag räknas med i nämnaren. Ett svar citerar måldokumentet när minst ett av dess `chunk_id` hör till det dokumentet. DOC-012 finns på två positioner, och ett citat ur fel DOC-012 räknas inte.

**Vad siffrorna inte säger:**
- Ett godkänt svar har citat som finns i underlaget. Andelen säger inte om citaten besvarar frågan.
- En tom lista från Claude räknas som ett avvisat svar, också när ingen chunk besvarar frågan och listan är rätt svar.
- Den tredje andelen beror på vektorerna och tröskeln, inte på Claude. Med samma vektorer är den densamma som "Osynliga måldokument utan träff" för `top_k` 3 och tröskeln 0,50 i avsnittet "Hämtning".

**Facit kommer inte från svaret:** `evaluation.py` får veta vilka `chunk_id` ett svar citerar och räknar själv ut måldokumentet och vem som får se det, från `allowed_groups`. Modulen ligger under `answer` i lagren och får inte importera den.

**Varje läge har sitt eget avsnitt i `reports/eval.md`:** `eval` byter ut "Hämtning" och `eval --answers` byter ut "Svar". Ett avsnitt slutar före nästa rad som börjar med `# ` eller `## `, eller i slutet av filen. Egen text inne i avsnittet byts ut med det, och texten utanför ligger kvar. Ett avsnitt som saknas läggs sist, och en tom rad skiljer det nya avsnittet från texten runt det. Filen läses när körningen är klar och byts ut i ett steg. Har en annan körning ändrat filen under skrivningen läses den om, så att båda körningarnas avsnitt finns kvar.

**En lucka är kvar:** sparar en annan körning mellan den sista läsningen och bytet försvinner dess avsnitt. Mellan dem ligger inget arbete, varken anrop eller skrivning. Ett fillås hade stängt luckan, men det görs på olika sätt i Windows och Unix. Det är inte värt koden när en operatör kör kommandot för hand.

**Fel:** `ANTHROPIC_API_KEY` läses innan något skickas. Ett misslyckat anrop till Claude ger `Anropet till Claude misslyckades: <orsak>` och exit 1. Då skrivs inga andelar ut, och `reports/eval.md` är som förut.

**Beteendeändringar i `eval`:**
- Text utanför avsnittet "Hämtning" ligger kvar i `reports/eval.md`. Förut ersattes hela filen.
- En `reports/eval.md` som inte går att läsa ger `Filen 'reports/eval.md' kunde inte läsas.` och exit 1 innan något skickas. Det gäller en mapp på filens plats, en fil utan läsrättighet och en fil som inte är UTF-8. Förut gav mappen en traceback efter anropet till OpenAI, och de andra två ersattes.
- En dokumenttext som inte går att koda, som JSON-escapen `"\ud800"`, ger `Ett dokument har tecken som inte går att skicka` och exit 1 innan något skickas, om någon användare får se dokumentet. Förut gav den en traceback.

**Kvar:** ett dokument-id som inte går att koda stoppar `eval --answers` först efter anropet till OpenAI, som i `ask`. En mapp `reports` utan skrivrättighet ger en traceback i båda lägena, efter att andelarna har skrivits ut. Det gjorde den redan i `eval`.

**Riktiga Claude är inte körd:** `reports/eval.md` har därför inget avsnitt "Svar" än. Den 2026-12-23 kördes `embed`, `eval` och `eval --answers` mot riktiga OpenAI i en isolerad kopia, med Claude stubbad. `eval` gav samma `reports/eval.md` som den incheckade. 100 av de 210 fallen gick vidare till stubben, som citerade varje chunk den fick. Andelarna blev 0,864, 0,864 och 0,897. De två sista är desamma som i raden för `top_k` 3 och tröskeln 0,50. Med de vektorerna kan andelen svar som citerar måldokumentet inte bli högre än 0,864, eftersom dokumentet bara skickas till Claude i de fallen.

**Kontroll:** `tests/test_eval_command.py` kör båda lägena med båda API:erna stubbade. Ett test citerar varje skickad chunk och kräver att andra och tredje andelen då är desamma som i raden för `top_k` 3 och tröskeln 0,50 i "Hämtning". `tests/test_evaluation.py` prövar andelarna och bytet av avsnitt. Mutanterna med `eval-answers` i namnet, `eval-unreadable-saved-file-exits-zero` och `eval-unsendable-document-exits-zero` i `scripts/lock_mutants.sh` låser nycklarna och exit-koderna.
