# Stcks · Catalyst Radar 🎯

Vindt bedrijven die afstevenen op een **koersbepalend event** (FDA-beslissing, fase 3-resultaten,
overname/strategische review, EU-goedkeuring) **voordat het publiek erop ingespeeld is**, en stuurt je een push.

Draait automatisch via GitHub Actions (om de 2 uur op weekdagen, 1x in het weekend) en publiceert een
mobiel dashboard op GitHub Pages.

## 🏆 Analisten-tracker (eerste tabs van het dashboard)

Volgt de ratings (Strong Buy, Buy, Hold, Sell …) en koersdoelen van topanalisten, zoals WallStreetZen/TipRanks,
maar **gratis**, en meet zelf hoe goed ze scoren.

- **Tab Analisten**: ranglijst met score 0-100 = 60% succesratio (rating ging de goede kant op binnen 12 maanden)
  + 40% gemiddeld rendement t.o.v. de S&P 500. Klik op een analist voor de **grafiek** (koers met ▲ Buy / ● Hold / ▼ Sell
  op elke ratingdag), het resultaat per rating, hun huidige mening per aandeel (met koersdoel en upside) en de volledige historiek.
- **Tab Ratings**: alle nieuwe en oude ratings, filterbaar op gevolgde analisten, up/downgrades, Strong Buy/Buy/Hold/Sell/Strong Sell, met koersdoel, en ticker.
- **Tab Aandelen**: per aandeel de huidige meningen (laatste 12 maanden) van de beste en vastgepinde analisten, met gemiddeld koersdoel en upside t.o.v. de laatste koers.
- **Tab Mijn lijst**: analisten die je vastpint (ook via ☆ naast een naam) staan **altijd bovenaan** de tab Analisten, ook met een lage score.
  De lijst wordt in de browser bewaard; zet de namen ook in `config.json` → `"analysts_pinned": ["Naam", "Naam (Firma)"]`
  zodat de server hun ratings en historiek opzoekt (de tab geeft die regel kant-en-klaar).
- **🚀 Kansen (vroege koopsignalen)**: aandelen waar de beste analisten (top 30 op score, of score ≥ 60, + je vastgepinde)
  recent positief over zijn (upgrade, Strong Buy, nieuwe dekking met Buy, hoger koersdoel), met een kansscore, filters
  "🟢 nog niet gestegen" en "2+ top-analisten", en een mini-grafiek. De top-analisten worden **elke run** apart gezocht
  (laatste 2 dagen) zodat nieuwe calls binnen ±2 uur binnen zijn, en er komt een **push** bij een nieuwe call van een
  top-analist (ook als je die niet volgt) en bij een cluster (2+ top-analisten op hetzelfde aandeel binnen 14 dagen).
  Uitzetten: `"analyst_push_top": false`.
- **💰 Signalen volgen**: per analist het rendement als je elk signaal had gevolgd (gelijk gewicht, Buy = kopen, Sell = short,
  Hold = niets, call vervalt na 12 maanden) t.o.v. de S&P 500. De ranglijst kan hierop sorteren, ook enkel voor **ontdekte**
  analisten die nog niet in je lijst staan.
- Per analist: grafiek **"Alle signalen op alle aandelen"** (één rij per aandeel) en een tabel met het **huidige signaal op elk
  aandeel** dat die analist volgt (koersdoel, koers nu, upside nu, resultaat sinds het signaal).
- **Ontdekken**: de server zoekt ook per site (TipRanks, TheFly, MarketBeat, Benzinga, StreetInsider, …), per populair aandeel
  (±150) en maand per maand terug in de tijd. Analisten die vaak opduiken worden automatisch gevolgd (tot 80, best scorende eerst).
- **⚡ Strong Buy / Strong Sell** (ook "conviction list", "top pick", "focus list") worden apart herkend: gevuld label, ▲▲/▼▼ in de grafiek en een eigen succesmeting.
- **🎯 Koersdoelen**: lijn in de grafiek, upside op de ratingdag, of het doel binnen 12 maanden gehaald werd (en na hoeveel dagen) en de afwijking na 12 maanden. Koersdoelen van vóór een aandelensplitsing (bv. NVIDIA 10:1) worden omgerekend.
- **Push** (ntfy) bij een nieuwe rating van een gevolgde analist.
- Alles wat vroeger in het dashboard stond, zit nu onder de laatste tab **Radar & meer ▸** (met subtabs).

Bronnen (alle gratis):

| Bron | Wat | Nodig |
|---|---|---|
| **Google News RSS** | Rating-headlines per analist, per firma en per (firma, aandeel). Elke run wordt ook een stuk **historiek** doorzocht (maand per maand terug, standaard 5 jaar, ±150 zoekvensters per run), plus marktbrede zoekopdrachten ("upgrades", "strong buy", "top pick" …) en per firma, zodat ook nieuwe analisten ontdekt worden (vaak genoemde worden automatisch mee gevolgd) tot alles gedaan is | niets |
| **Financial Modeling Prep** | Koersdoel-berichten **met analistnaam** + volledige rating-historiek per aandeel en firma | gratis key → secret `FMP_API_KEY` (gratis plan: 250 calls/dag, de tracker blijft onder `analyst_api_per_day`) |
| **Finnhub** | Upgrade/downgrade-historiek per aandeel (op firmaniveau) | gratis key → secret `FINNHUB_API_KEY` |
| **`analyst_ratings.csv`** | Ratings die je zelf toevoegt (bv. oude ratings die je op een website ziet) | niets |

Een headline noemt vaak enkel de firma ("Citi upgrades Dell to Buy"). Zo'n rating wordt aan een analist toegewezen als
die het aandeel bij die firma volgt (gezien in een headline met hun naam, via FMP, of via `tickers` in config.json);
in het dashboard staat dat als **"via firma"**. Alles wordt bewaard in `state/analysts.json`, dus de historiek groeit elke run.

Analisten volgen: `config.json` → `radar` → `analysts`:

```json
"Harsh Kumar": {"firms": ["Piper Sandler", "BMO Capital"], "sector": "Semiconductors", "tickers": ["NVDA", "AMD"]}
```

- `firms`: de firma('s) zoals ze in headlines staan (zie `FIRMS` in `radar/analysts.py` voor de herkende namen).
  Van firma gewisseld? Gebruik `{"Piper Sandler": ["", "2026-06-30"], "BMO Capital": ["2026-07-01", ""]}` (sinds/tot).
- `tickers` (optioneel): aandelen waarvan je zeker weet dat ze die volgen. De dekking wordt ook automatisch geleerd.
- `aka` (optioneel): andere schrijfwijzen, bv. `["Tim Arcuri"]`.

Analisten die vaak op naam in het nieuws komen maar die je niet volgt, verschijnen als **"ontdekt"**. Zo vind je
nieuwe goede analisten. Instellingen: `analyst_backfill_years`, `analyst_backfill_per_run`, `analyst_push`,
`analyst_min_ratings` (zie `DEFAULTS` in `radar/analysts.py`).

**Beperking:** headlines zijn geen volledige database. Je krijgt een groot deel van de ratings, niet alle. FMP/Finnhub
vullen veel aan. Gebruik de score als richting, niet als absolute waarheid.

## Wat wordt er gescand?

| Bron | Wat | Waarom |
|---|---|---|
| **SEC full-text search** (8-K / 6-K, laatste 45 dagen) | PDUFA-data, "topline data expected in Q1 2027", advisory committees, CHMP, "strategic alternatives", ongevraagde biedingen, Breakthrough/Priority Review | Officiële bron; elke zin moet een *toekomstige* datum noemen |
| **ClinicalTrials.gov** | Fase 3-studies van beursgenoteerde sponsors waarvan de primaire afronding net voorbij is / eraan komt | Topline volgt meestal 1-4 maanden later en weinig mensen kijken hier |
| **Google News** | Marktbrede catalyst-headlines + per kandidaat: hoeveel aandacht is er al? Is het event al gebeurd? | "Publiek nog niet ingespeeld" meten |
| **Koersdata** (Yahoo) | 1m/3m-rendement, afstand tot top, volume-spike | Al opgelopen = (deels) ingeprijsd |
| **SEC Form 4** | Insiders die met eigen geld kopen | Overtuiging van mensen die het weten |
| **SEC Schedule 13D/13G** | Nieuwe/groeiende belangen ≥5%: activisten, biotech-specialisten (RA Capital, Baker Bros, …) | Smart money bouwt posities op vóór events |
| **SEC 13F** (kwartaal) | Volledige portefeuille van bekende beleggers, standaard **Stan Druckenmiller** (Duquesne): nieuw / bijgekocht / verkocht. Tab *Beleggers* + push bij elke nieuwe 13F | Meer beleggers volgen: `config.json` → `radar` → `gurus` → `"Naam": CIK` (CIK opzoeken op sec.gov/edgar/search) |
| **OpenInsider** (SEC Form 4, marktbreed) | *Cluster buys* (meerdere insiders tegelijk) en CEO/CFO-aankopen ≥ $100k. Tab **Insiders** met een eigen score: insiders + cijfers + koers + andere smart money. Push vanaf `insider_alert_min` | Het "Finviz-insiders"-idee: de sterkste insider-signalen volgens onderzoek |
| **SEC XBRL** (cijfers) | Omzet per kwartaal en jaar: groei j/j, versnelt of vertraagt, nettomarge, vrije kasstroom, verwatering. Telt mee in beide scores | Evolutie van de cijfers per kwartaal en jaar |
| **US House (STOCK Act)** | Aandelentransacties van leden van het Huis, o.a. **Nancy Pelosi**. Tab **Politici** + push bij nieuwe meldingen van `politicians_follow` | Let op: tot 45 dagen vertraging. Senaat blokkeert automatische toegang |
| **13F** (uitgebreid) | Buffett, Tepper, Klarman, Loeb, Coleman, Laffont, Cathie Wood, Druckenmiller. **Goldman Sachs** staat erbij maar telt niet mee in de score (`"score": false`), omdat het vooral om klantenstromen gaat | |
| **Media (RSS)** | YouTube (Stijn Bynens, CNBC, Goldman Sachs), podcasts (De Beursvoyeurs, De Beurs van Tegenwoordig, Thomas Guenter, GS Exchanges), CNBC. Tab **Media** | Contrarian: veel aandacht kost punten. Aanpassen in `config.json` → `radar` → `media` |
| **Track record** | Elk signaal (catalyst, insider, politicus, goeroe, media) wordt opgeslagen met de koers van die dag en na 1/3/6 maanden vergeleken met de S&P 500. Tab **Resultaten** | Zo zie je welke bron je écht beter maakt |
| **Claude** *(optioneel)* | Leest het bewijs van de top 12 en schrijft een thesis + "al ingeprijsd?" + grootste risico | Filtert ruis en boilerplate |

Alles hierboven draait gratis op GitHub Actions: geen betaalde API's nodig. Alleen de Claude-thesis gebruikt een (optionele) betaalde API-key.

## Score (0-100)

`catalyst` (soort event × timing, sweet spot 2 weken – 4 maanden) + `size` (small/mid caps bewegen het meest)
+ `priced` (nog niet gestegen) + `attention` (weinig headlines) + `insiders` + `stack` (meerdere catalysts)
+ `fund` (omzetgroei/versnelling, winstgevendheid, verwatering) + `politicians` + `hype` (veel media = te laat).
**Hot ≥ 72 · Radar ≥ 55.** Push vanaf `alert_min_score` (standaard 65) en een aftelling 14 en 3 dagen voor een exacte datum.

## Instellen

GitHub → Settings → Secrets and variables → Actions:

- `SEC_CONTACT_EMAIL` *(verplicht)*: SEC vraagt een contactadres in de User-Agent.
- `NTFY_TOPIC` *(aanbevolen)*: geheim topic-naam; installeer de **ntfy**-app en abonneer je op hetzelfde topic.
- `FMP_API_KEY` / `FINNHUB_API_KEY` *(optioneel, gratis)*: extra analisten-ratings (zie hierboven).
- `ANTHROPIC_API_KEY` *(optioneel)*: zet de Claude-analyse aan (model `claude-opus-5-5`, gecachet per kandidaat
  zodat ongewijzigde kandidaten niet opnieuw geanalyseerd worden).

Watchlist: zet tickers in `companies.txt`. Die worden altijd gecheckt en je krijgt een push bij elke nieuwe catalyst.
Drempels en limieten: sectie `"radar"` in `config.json`.

Lokaal draaien:

```bash
pip install -r requirements.txt
SEC_CONTACT_EMAIL=jij@voorbeeld.be python -m radar      # dashboard in site/index.html
python -m unittest discover tests
```

## Beperkingen

- Puur Europese aandelen zonder SEC-notering worden alleen via nieuws en de watchlist gevonden
  (argenx wel volledig: dat bedrijf dient 6-K's in bij de SEC).
- Datums komen uit bedrijfscommunicatie; bedrijven schuiven die soms op. Lees altijd de bron (link bij elke catalyst).
- FDA- en studie-events zijn **binair**: een afwijzing of mislukte studie kan 30-70% koersverlies geven.
  Dit is een onderzoekstool, geen beleggingsadvies.

## Oude CompanyPulse-screener

De vorige fundamentele screener (`pulse.py`, `discover.py`, …) staat nog in de repo maar draait niet meer in de
workflow. Terugzetten: in `.github/workflows/daily.yml` `python -m radar` vervangen door `python pulse.py`.
