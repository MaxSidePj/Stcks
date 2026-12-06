# Stcks · Catalyst Radar 🎯

Vindt bedrijven die afstevenen op een **koersbepalend event** (FDA-beslissing, fase 3-resultaten,
overname/strategische review, EU-goedkeuring) **voordat het publiek erop ingespeeld is**, en stuurt je een push.

Draait automatisch via GitHub Actions (om de 2 uur op weekdagen, 1x in het weekend) en publiceert een
mobiel dashboard op GitHub Pages.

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
