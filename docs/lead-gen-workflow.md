# Flujo y arquitectura de Lead Gen

English: [docs/lead-gen-workflow.en.md](lead-gen-workflow.en.md)

Documento editable del pipeline de inteligencia de leads: primero la Etapa 0 de recogida de datos del cliente / intake, después cómo se busca, se enriquece y se entrega, y cómo se presenta el resultado para que otros agentes lo lean siempre igual.

Los ejemplos usan arquetipos genéricos (pipeline B2B / recruitment, anuncios de un portal inmobiliario, negocios locales de Google Maps o del BORME, campañas de outreach seguidas en un CRM). Los datos de campaña viven en `data/` y no se versionan. Este archivo no incluye nombres de cliente, URLs de hojas, correos, teléfonos ni filas de leads.

Cada pull request que cambie este documento añade una fila a la tabla [Cambios](#cambios).

## 1. Visión general y mapa de herramientas

Lead Gen empieza por la **Etapa 0: recogida de datos del cliente / intake**. Esa etapa construye y revisa el paquete de campaña del cliente. Solo cuando el paquete está completo y revisado corre el pipeline de ejecución: `seed_scrape → enrich → score → dedupe → export`. El coste de cada lista sigue visible para el operador. El código es agnóstico de sector y de país. El vertical, la geografía y las reglas de encaje viven en el paquete de campaña, no en valores por defecto del código.

**Puerta:** no corre ninguna búsqueda de semillas, scraping ni enriquecimiento hasta que la Etapa 0 (recogida de datos del cliente / paquete de campaña) esté completa y revisada. Los nombres de paso del arnés en `agent/harness/steps.py` siguen siendo `seed_scrape`, `enrich`, `score`, `dedupe` y `export`. Esos pasos consumen el paquete de la Etapa 0; no lo sustituyen.

### Enfoque de lead magnet: ahorro por lead

Este toolkit gratuito existe para **ahorrar dinero por lead**. Una IA local o en la nube, dejada a su aire, entra en bucles de búsqueda, relanza consultas y quema créditos de API y de enriquecimiento sin un tope visible. La Etapa 0 corta ese gasto hasta que el paquete de campaña está revisado. El arnés de la [sección 3](#3-arnés-de-orquestación-agnóstico-de-plataforma-platform-agnostic-orchestration-harness) fija después el orden de los pasos en código, limita al modelo a rellenar un JSON por etapa y corta la sesión cuando se alcanza el máximo de llamadas a herramientas o de coste. El operador paga por una lista acotada.

Hay dos embudos en el mismo repositorio:

- **Empresa** (`company_outreach`): semillas de empresa, match de ICP, Apollo para el decisor, enriquecimiento de web y LinkedIn, score, QA y segmentos.
- **Talento** (`talent_search`): semillas de personas, deduplicación, match, perfil, email y teléfono. No sustituye al embudo de empresa.

Superficies de operador:

| Superficie | Qué hace |
|---|---|
| Paquete de campaña de la Etapa 0 | Recogida de datos del cliente / intake. Escribe el paquete revisado en `data/clients/<client_slug>/` (gitignored) y en una carpeta privada de Drive. Obligatorio antes de cualquier semilla, scrape o enriquecimiento. |
| `GET /builder` | Crea cliente, ICP y campaña. Activa módulos de enriquecimiento y estima el coste por lead. Guarda `enrichment_plan.json`. |
| `scripts/run_harness.py` | Ejecuta el arnés ya implementado: `seed_scrape → enrich → score → dedupe → export`, con proveedor, tope de tool calls y tope de coste. `--demo` no pide claves. |
| `scripts/stage_*.py` y `scripts/run_deterministic_campaign.py` | Ejecutan el embudo por etapas y dejan un CSV inspeccionable en cada paso. |
| `POST /run` | Misma tubería para semillas curadas o un CSV de Apollo ya exportado. El cuerpo lleva `sender` e `icp`. |
| `GET /dashboard` | Libro de costes y panel del arnés (proveedor, tope de llamadas, paso en vivo, motivo de parada). Lo regeneran `scripts/build_cost_dashboard.py` y `scripts/serve_cost_dashboard.py`. |
| `scripts/publish_audit_sheet.py` | Publica cada CSV de etapa en una pestaña de auditoría. |
| `scripts/publish_campaign_sheet.py` | Publica la hoja de trabajo de la campaña (semillas, enriquecidos, log de lotes). |

### Mapa del repositorio

El paquete de aplicación es `agent/`. No hay un árbol `src/` de pipeline.

```text
main.py                         FastAPI: /run, /health, webhook de teléfono, /dashboard, /builder
agent/pipeline.py               Orquestación de una ejecución (semillas curadas o CSV de Apollo)
agent/models.py                 Modelos: ICP, semilla, contacto, lead, análisis web
agent/stages/                   discovery, contacts, website, apollo_csv, report
agent/integrations/             apollo, apify, firecrawl, treg, llm, sheets, drive
agent/dashboard/                Rutas y estáticos del ledger y del builder
agent/utils/                    Semillas, reglas ICP, puertas, score, segmentos, handoff, costes
agent/webhooks/apollo_phone.py  Recepción opcional del webhook de teléfono
scripts/                        CLIs de etapa, publicación a Sheets, dashboard, talento
data/                           Local y gitignored: clients, ICPs, campañas, stages
examples/                       Esquema de ejemplo del dashboard de costes
tests/
```

Layout de una campaña (local, gitignored). La Etapa 0 escribe aquí el paquete de campaña y guarda una copia en Drive privado. Nada de este árbol se versiona:

```text
data/clients/<client_slug>/
  icp.md                       # Etapa 0: ICP legible
  offer.md                     # Etapa 0: oferta principal
  proofs.md                    # Etapa 0: solo pruebas verificadas
  lead_magnets.md              # Etapa 0: activos existentes frente a ángulos recomendados
  campaign_brief.md            # Etapa 0: canales, remitente, legal, CTA, DNC, QA
  icps/{icp_id}/icp.json       # ICP máquina que consume el embudo
  campaigns/in_progress/{campaign_id}/
    campaign.json              # apunta a icp_id
    icp.json                   # copia de reglas para las herramientas de etapa
    seed_sources.json
    enrichment_plan.json
    run_payload.json           # sender, oferta, ICP de runtime
    stages/                    # 01_raw_seeds.csv … 08_outreach_segments.csv
```

`data/campaigns/{campaign_id}/` es un enlace de compatibilidad hacia esa carpeta. Ver [DATA-LAYOUT.md](../DATA-LAYOUT.md).

### Herramientas externas

```mermaid
flowchart LR
  subgraph stage0 [Etapa 0 recogida de datos del cliente]
    pack["Paquete de campaña revisado"]
    localPack["data/clients/client_slug"]
    drivePack["Copia en Drive privado"]
    pack --> localPack
    pack --> drivePack
  end

  subgraph repo [Lead-generation]
    builder["Builder y dashboard"]
    stages["scripts de etapa"]
    integrations["agent/integrations"]
  end

  subgraph busqueda [Busqueda]
    sheetsIn["CSV o semillas curadas"]
    apifySearch["Apify SERP y Google Maps"]
    liCompanies["Apify busqueda de empresas en LinkedIn"]
  end

  subgraph enriquece [Enriquecimiento]
    apollo["Apollo personas, email y telefono"]
    apifyWeb["Apify crawl de la web"]
    firecrawl["Firecrawl opcional"]
    treg["Treg perfil y posts de LinkedIn"]
    llm["Gemini Flash y luego OpenAI mini"]
  end

  subgraph entrega [Entrega]
    gsheets["Google Sheets y Drive"]
    csvOut["CSV de etapa y handoff JSON"]
  end

  pack --> builder
  builder --> stages
  stages --> integrations
  sheetsIn --> stages
  integrations --> apifySearch
  integrations --> liCompanies
  integrations --> apollo
  integrations --> apifyWeb
  integrations --> firecrawl
  integrations --> treg
  integrations --> llm
  integrations --> gsheets
  stages --> csvOut
```

| Herramienta | Papel en este repositorio |
|---|---|
| Google Sheets y Drive | Entrega de la pestaña `Leads`, registros `Dedup` y `ContactDedup`, hoja de campaña (`Seeds`, `Enriched`, `Batch Log`) y hoja de auditoría (una pestaña por etapa). Cuenta de servicio. |
| Apify | Semillas: `apify/google-search-scraper` (un dominio registrable por resultado) y `compass/crawler-google-places` (negocios locales). Crawl web por defecto: `apify/website-content-crawler`. LinkedIn de empresa: `harvestapi/linkedin-company`. Perfil de persona: `apimaestro/linkedin-profile-detail`. Posts: `harvestapi/linkedin-profile-posts` (máximo 5). |
| Treg | Enriquecimiento de LinkedIn cuando `LINKEDIN_ENRICH_PROVIDER=treg` (`TREG_TOKEN`): perfil, posts, ficha de empresa y empleos. El crawl de la web y Google Maps siguen en Apify. |
| Apollo | Primera fuente de email personal y de `linkedin_url` del decisor. También enriquecimiento de organización y, si el plan lo activa, reveal de teléfono. El webhook de teléfono es un servicio aparte. |
| Crawl web y LLM | El LLM solo analiza la web ya rastreada (`WEBSITE_PROVIDERS`: Gemini Flash y, si falla, OpenAI mini). No hay prefiltro ni cualificación por LLM. El modo `website_analysis_mode` es `full` o `hiring_first`. |
| Firmografía de semillas Google | Solo con coincidencia de dominio. Un `employees: 0` de esa fuente significa tamaño desconocido. |

Actores que no se vuelven a usar: `harvestapi/linkedin-profile-scraper`, `automation-lab/linkedin-company-scraper`, `afanasenko/linkedin-jobs-scraper`.

Apollo `mixed_companies/search` no está registrado como fuente de semillas. Descubrir empresas por esa API cuesta mucho más que enriquecer una semilla ya elegida. Las fuentes de semilla de empresa son `csv_ingest`, `linkedin_companies`, `google_search` y `google_maps` (`agent/utils/seed_sources.py`). `linkedin_jobs` queda fuera del camino por defecto.

## 2. Etapa 0: recogida de datos del cliente / intake

La Etapa 0 es la primera etapa del pipeline de Lead Gen. Corre **antes** de cualquier búsqueda de semillas, scraping o enriquecimiento. El resultado es un **paquete de campaña del cliente** revisado. El pipeline de ejecución (`seed_scrape → enrich → score → dedupe → export`) consume ese paquete. No inventa el ICP, la oferta, las pruebas ni las restricciones de outreach del cliente.

**Puerta:** no corre ninguna búsqueda de semillas, scraping ni enriquecimiento hasta que la Etapa 0 (recogida de datos del cliente / paquete de campaña) esté completa y revisada.

Los artefactos se guardan en local, en `data/clients/<client_slug>/` (gitignored), y en una carpeta privada de Drive. Nunca se versionan en git. Este repositorio público documenta solo la lista de comprobación. Los ejemplos usan arquetipos genéricos de vertical (servicios B2B, recruitment, oficios locales, anuncios de portal). No pegues aquí nombres de cliente, URLs de hojas o documentos, correos, teléfonos, secretos ni filas de leads.

```mermaid
flowchart TD
  stage0["Etapa 0: recogida de datos del cliente / paquete de campaña"]
  review["Revision del operador: paquete completo"]
  pipeline["Pipeline de ejecucion: seed_scrape → enrich → score → dedupe → export"]
  blocked["Parada: semillas, scraping y enriquecimiento siguen apagados"]

  stage0 --> review
  review -->|completo y revisado| pipeline
  review -->|incompleto| blocked
```

### Lista de intake del cliente

Cada artefacto de abajo se obtiene o se construye a partir del cliente antes de que corra cualquier fuente de semillas. Si falta uno, la puerta sigue cerrada.

#### 1. ICP (`icp.md` + `icp.json`)

- Verticales e industrias objetivo, más las industrias excluidas.
- Geografías: países, regiones y, cuando la campaña está acotada, la ubicación del decisor.
- Tamaño de empresa y rango de facturación.
- Personas y cargos compradores primarios y secundarios.
- Criterios negativos y de exclusión: dominios, patrones de nombre, reclutadores, megaempresas, keywords fuera de ICP.
- Disparadores de compra y señales de contratación que las etapas posteriores de score y web puedan buscar.

`icp.md` es el brief legible para el operador. `icp.json` es la copia máquina que lee el embudo. Los dos archivos deben coincidir.

#### 2. Oferta principal (`offer.md`)

- Propuesta de valor en un párrafo corto.
- Pilares de servicio o de producto.
- Diferenciadores clave frente a alternativas genéricas de ese vertical.
- Restricciones de precio y de condiciones que el outreach no debe contradecir.
- Ángulos de oferta outbound por persona, para el comprador primario y el secundario.

#### 3. Pruebas (`proofs.md`)

- Casos de éxito verificados, con métricas exactas.
- Testimonios nominativos de clientes que el cliente ha aprobado para reutilizar.
- Certificaciones e insignias de cumplimiento.
- Estadísticas de partners y de capacidad.
- Valoraciones públicas, con la fuente nombrada.

Cero afirmaciones inventadas. Si una métrica, una cita o una insignia no se puede verificar, queda fuera del paquete.

#### 4. Lead magnets y activos de conversión (`lead_magnets.md`)

Mantén dos listas separadas:

- **Activos gratuitos existentes y verificados:** calculadoras, herramientas de presupuesto instantáneo, cursos, guías, auditorías, kits de muestra y cualquier otro activo que el cliente ya publique.
- **Ángulos recomendados de lead magnet outbound de baja fricción:** ideas para una campaña posterior. Son propuestas, no activos en vivo, hasta que el cliente confirme que existen o que se van a entregar.

#### 5. Otros inputs de campaña (`campaign_brief.md`)

- Canales de outreach.
- Idioma y tono.
- Identidad del remitente y datos legales o de cumplimiento, incluido el nombre legal, el NIF o CIF cuando haga falta, y el texto de baja.
- CTA y enlace de reserva de calendario.
- Listas de supresión y DNC.
- Criterios de smoke test y de aprobación de QA que el operador usará antes de una ejecución de pago.

### Qué significa "completo y revisado"

- Los cinco artefactos existen en `data/clients/<client_slug>/` y tienen copia en Drive privado.
- `icp.md` e `icp.json` coinciden en verticales, geo, tamaño, personas, exclusiones y disparadores.
- Las pruebas contienen solo afirmaciones verificadas.
- Los lead magnets separan los activos existentes de los ángulos outbound recomendados.
- El brief de campaña cubre canal, idioma, remitente y datos legales, CTA, supresión y criterios de QA.
- El operador da el visto bueno. Solo entonces pueden correr `seed_scrape`, un CLI de fuente de semillas o cualquier etapa de enriquecimiento.

### Cómo la Etapa 0 alimenta el pipeline de ejecución

El paquete de campaña se convierte en los archivos máquina que el embudo ya lee: `icp.json`, `campaign.json`, `seed_sources.json`, `enrichment_plan.json` y `run_payload.json`. Los nombres de paso del arnés siguen siendo `seed_scrape`, `enrich`, `score`, `dedupe` y `export`. La Etapa 0 es la puerta de intake delante de esa secuencia.

## 3. Arnés de orquestación agnóstico de plataforma (Platform-Agnostic Orchestration Harness)

El arnés está implementado en `agent/harness/` y es la capa que ejecuta el embudo. El orden de los pasos, las transiciones y el corte de la sesión viven en código. El LLM no dirige la tubería: en cada etapa recibe un contexto acotado y devuelve un JSON que el arnés valida contra un esquema estricto. Si el JSON no encaja, el paso falla o se reintenta dentro del tope; el modelo no elige la siguiente acción ni lanza búsquedas por su cuenta.

CLI: `python scripts/run_harness.py --demo`. Dashboard: panel del arnés en `/dashboard`. Topes: `HARNESS_MAX_TOOL_CALLS` y, opcional, `HARNESS_MAX_SPEND_USD`. Proveedor: `LLM_PROVIDER`.

```mermaid
flowchart TD
  stage0["Etapa 0: recogida de datos del cliente / paquete de campaña"]
  review["Paquete de campaña revisado"]
  subgraph codigo [Pasos deterministas definidos en codigo]
    seed["seed scrape"] --> enrich["enrich"] --> score["score"] --> dedupe["dedupe"] --> export["export"]
  end
  stage0 --> review --> seed

  subgraph etapa [En cada etapa el LLM solo rellena un esquema]
    ctx["Contexto acotado de la etapa"]
    llm["LLM: JSON del esquema, sin elegir el siguiente paso"]
    valid["Arnes valida el JSON"]
    ctx --> llm --> valid
  end

  subgraph adapter [Capa adaptadora ligera]
    thin["Thin adapter"]
    openai["ChatGPT / OpenAI"]
    claude["Claude / Anthropic"]
    grok["Grok"]
    gemini["Gemini"]
    local["Ollama / vLLM"]
    thin --> openai
    thin --> claude
    thin --> grok
    thin --> gemini
    thin --> local
  end

  subgraph corte [Limite duro y circuit breaker]
    cap["Tope de tool calls y de coste por ejecucion"]
    stop["Corte automatico de sesion"]
    cap --> stop
  end

  seed --> ctx
  enrich --> ctx
  score --> ctx
  llm --> thin
  valid --> enrich
  valid --> score
  valid --> dedupe
  stop -.-> seed
  stop -.-> enrich
  stop -.-> score
  stop -.-> dedupe
  stop -.-> export
```

| Pieza | Qué hace | Límite |
|---|---|---|
| Pasos deterministas | `seed scrape` → `enrich` → `score` → `dedupe` → `export`. El orden y las transiciones están en `agent/harness/steps.py` (`HARNESS_STEPS`). `scripts/run_harness.py` recorre esa tabla. El embudo de empresa de la sección 4 instancia esas etapas con puertas extra (match ICP, Apollo, QA, segmentos); esas puertas también viven en código. La Etapa 0 queda delante de esta secuencia y no es un paso del arnés. | El prompt deja de decidir el siguiente paso. |
| Esquemas estrictos por paso | Cada paso tiene un modelo Pydantic v2 en `agent/harness/schemas.py` (`extra=forbid`). Claves de control como `next_step` o `tool_calls` se rechazan. Un JSON inválido admite como máximo 1–2 reparaciones, contadas contra el tope. | El LLM queda limitado a rellenar el esquema: no decide la siguiente acción ni lanza búsquedas por su cuenta. |
| Límite duro y corte de sesión | `agent/harness/guard.py` cuenta cada llamada a LLM, Apollo, Apify, Firecrawl y Treg. Al alcanzar `HARNESS_MAX_TOOL_CALLS` o `HARNESS_MAX_SPEND_USD` se mata la sesión, se conservan los JSON parciales y `summary.json` anota llamadas usadas frente al tope, motivo de parada y coste/ahorro estimado. | Al llegar al tope, la sesión se cierra. |
| Capa adaptadora ligera | `agent/integrations/llm_adapter.py` es un único `complete()` hacia ChatGPT/OpenAI, Claude/Anthropic, Grok, Gemini o un modelo local vía Ollama/vLLM/LM Studio. Si faltan credenciales, falla al momento. Si `LLM_PROVIDER` no está definido, la etapa web sigue usando `WEBSITE_PROVIDERS` (Gemini Flash y, si falla, OpenAI mini). | El pipeline habla con el adaptador, y el adaptador habla con el proveedor elegido. |

El ahorro por lead sale de esas cuatro piezas juntas: menos llamadas, ninguna búsqueda improvisada y un corte automático cuando el presupuesto de la ejecución se agota.

## 4. Flujo paso a paso

La Etapa 0 escribe y revisa el paquete de campaña. Tras esa puerta, el embudo de empresa escribe un CSV por etapa, de la semilla a la entrega. Cada rechazo queda en su propio archivo para poder auditarlo.

```mermaid
flowchart TD
  stage0["Etapa 0: recogida de datos del cliente / paquete de campaña"]
  review["Revisado: icp.md, icp.json, offer.md, proofs.md, lead_magnets.md, campaign_brief.md"]
  intake["Paquete máquina: icp.json, seed_sources.json, enrichment_plan.json"]
  seed["Semilla: CSV, SERP, Maps o empresas de LinkedIn"]
  s1["01_raw_seeds.csv"]
  match["match_campaign_icp.py"]
  s2["02_icp_matched.csv"]
  r2["02_icp_rejected.csv"]
  dedupe["stage_dedupe.py: dedupe y puerta pre-Apollo"]
  s3["03_deduped.csv"]
  r3["03_pre_apollo_rejected.csv"]
  apollo["stage_apollo.py"]
  s4["04_apollo_contactable.csv"]
  r4["04_apollo_rejected.csv"]
  enrich["stage_enrich.py: web, LinkedIn, modulos del plan"]
  s5["05_enriched.csv"]
  score["stage_score.py"]
  s6["06_scored.csv"]
  qa["stage_qa_flags.py"]
  s7["07_qa_flags.csv"]
  seg["stage_segment.py"]
  s8["08_outreach_segments.csv"]
  out["CSV de la ejecucion, hoja y handoff JSON"]

  stage0 --> review --> intake --> seed --> s1 --> match
  match --> s2
  match --> r2
  s2 --> dedupe
  dedupe --> s3
  dedupe --> r3
  s3 --> apollo
  apollo --> s4
  apollo --> r4
  s4 --> enrich --> s5 --> score --> s6
  s6 --> qa --> s7
  s6 --> seg --> s8 --> out
```

| Paso | Script | Artefacto | Qué decide |
|---|---|---|---|
| 0. Recogida de datos del cliente / intake | Revisión del operador sobre el paquete de campaña | `icp.md`, `icp.json`, `offer.md`, `proofs.md`, `lead_magnets.md`, `campaign_brief.md` | Puerta: no hay semillas, scraping ni enriquecimiento hasta que el paquete esté completo y revisado. Los archivos quedan en `data/clients/<client_slug>/` (gitignored) y en Drive privado. |
| 1. Semilla | `scripts/run_seed_source.py` | `01_raw_seeds.csv` | Una fila por empresa: nombre, web, ubicación, sector, URL de origen. SERP: un dominio registrable; los directorios, redes, portales de empleo y TLD de gobierno o educación salen por las exclusiones integradas. El resto de exclusiones va en `config.exclude_domains` de esa campaña. Maps exige web. |
| 2. Match ICP | `scripts/match_campaign_icp.py` | `02_icp_matched.csv`, `02_icp_rejected.csv` | Reglas deterministas de `icp.json`: sector, tamaño, geo, títulos, keywords. Sin LLM. |
| 3. Dedupe y puerta | `scripts/stage_dedupe.py` | `03_deduped.csv`, `03_pre_apollo_rejected.csv` | Dedupe del lote. Después, la puerta previa a Apollo: tamaño, megaempresa, reclutador y dominios ya intentados. También la comprobación de la web de la semilla. |
| 4. Contacto | `scripts/stage_apollo.py` | `04_apollo_contactable.csv`, `04_apollo_rejected.csv` | Persona cuyo cargo encaja. `icp.contact_locations` filtra la ubicación de la persona. Sin persona en esa geo, la empresa sale. Un lead contactable lleva email personal revelado y `linkedin_url` devuelta por Apollo. Si falta el LinkedIn, se rechaza. `APOLLO_ALLOW_MISSING_DM_LINKEDIN=1` es la salida legacy. El CSV contactable se fusiona por email y no admite filas de solo email. |
| 5. Enriquecimiento | `scripts/stage_enrich.py` | `05_enriched.csv` | Solo corre sobre contactables, y después de la deduplicación de contacto. Web (Apify por defecto, Firecrawl si `WEBSITE_CRAWLER=firecrawl`), carreras con un salto extra al ATS, perfil y posts del decisor, empleos de empresa si el plan los deja activos. El teléfono de Apollo solo si `modules.apollo_phone` es verdadero. |
| 6. Score | `scripts/stage_score.py` | `06_scored.csv` | Solapamiento de keywords con `sender.services` y `target_pain_points`. En `hiring_first` el hiring sube el score. |
| 7. QA | `scripts/stage_qa_flags.py` | `07_qa_flags.csv` | Banderas para revisión humana: score límite, desajuste de ubicación, ausencia de términos que encajen. |
| 8. Segmentos | `scripts/stage_segment.py` | `08_outreach_segments.csv` | Agrupa por empresa, roles abiertos, seniority del comprador y tamaño frente al ICP. Los cubos de rol opcionales están en `icp.json` → `outreach_role_groups`. |
| 9. Entrega | `agent/stages/report.py`, scripts de publicación | CSV de la ejecución, pestaña `Leads`, `{run_id}_handoff.json` | La deduplicación entre ejecuciones usa las pestañas `Dedup` (dominio) y `ContactDedup` (email o LinkedIn) antes de posts, crawl y score. |

`scripts/run_deterministic_campaign.py` encadena estos pasos para semillas curadas. Los CLIs de etapa también se lanzan uno a uno.

Módulos que el builder puede encender o apagar en `enrichment_plan.json`: email Apollo, perfil y posts de LinkedIn, crawl web, ficha y empleos de la empresa, posts de Facebook o Instagram, Meta Ads, teléfono Apollo. `icp_match` y `dedupe` van siempre. Un `extract` aceptado en el plan añade columnas de campaña (`collector_extracts`) sin tocar el código compartido.

### Embudo de talento

Las campañas con `campaign_type: talent_search` usan `scripts/run_talent_campaign.py` y `scripts/stage_talent_*.py`. El entregable es una persona contactable, no el intel de la web de una empresa.

```mermaid
flowchart LR
  stage0["Etapa 0: paquete de campaña revisado"] --> t1["T01_raw_people.csv"]
  t1 --> t2["T02_deduped.csv"]
  t2 --> t3["T03_icp_matched.csv"]
  t3 --> t4["T04_profiles.csv"]
  t4 --> t5["T05_apollo_contactable.csv"]
  t5 --> t6["T06_phone_enriched.csv"]
```

Fuentes de semilla: `people_csv_ingest` y `linkedin_people`.

### Contactabilidad

Un lead de empresa se considera entregable cuando Apollo ha revelado el email personal y ha devuelto el LinkedIn del decisor. El descubrimiento de la empresa ocurre antes, con semillas web o CSV. El teléfono es un módulo aparte y asíncrono: `scripts/request_apollo_phone_reveals.py` y `scripts/import_apollo_phone_webhooks.py`.

## 5. Transformación de datos y entrega a otros agentes

Cada etapa aplana el registro un poco más. La fila que sale hacia otros agentes ya no es una semilla: es un lead con empresa, persona, prueba de origen y señales públicas.

| Momento | Forma de la fila |
|---|---|
| Semilla | Empresa, web, ubicación, sector, `source_url`. Aún no hay persona. |
| Tras Apollo | Se añaden nombre, cargo, email, estado del email y LinkedIn del decisor. Sin eso, la fila no sigue. |
| Tras enriquecer | Se añaden resumen web, servicios, hiring, roles abiertos, perfil y posts, y el teléfono si el módulo estaba activo. |
| Tras score, QA y segmento | Se añaden `lead_score`, `qa_flags` y columnas `segment_*` (empresa, rol, seniority, banda de tamaño, prioridad). |
| Handoff | El CSV de la ejecución más `{run_id}_handoff.json`. |

`agent/utils/campaign_handoff.py` escribe el JSON de handoff (`schema_version` `"1"`) junto al CSV. Lleva `campaign_id`, `run_id`, ruta del CSV, `sender`, `icp_machine` (el `icp.json`), `icp_runtime`, rutas de la campaña y un resumen (geo, bandas de tamaño, títulos, keywords, modo de análisis web, servicios y pain points del sender).

```mermaid
flowchart LR
  subgraph leadgen [Lead Gen]
    stage0["Paquete de campaña de la Etapa 0"]
    stages["stages 04 a 08"]
    camp["campaign.json, icp.json, enrichment_plan.json, run_payload.json"]
    handoff["run_id_handoff.json"]
    sheet["Libro Google Sheets"]
  end
  stage0 --> camp

  subgraph consumidores [Agentes que leen la entrega]
    email["TBO Email agent"]
    social["Social Content bot"]
  end

  stages --> handoff
  camp --> handoff
  stages --> sheet
  handoff --> email
  sheet --> email
  stages --> social
  sheet --> social
```

### TBO Email agent

Recibe la lista contactable y el contexto de campaña, no el encargo de volver a buscar empresas.

- CSV de etapa más rico disponible: `06_scored.csv` o `08_outreach_segments.csv`, y el CSV de la ejecución que apunta `leads_csv` en el handoff.
- JSON de campaña: `icp.json`, `campaign.json`, `run_payload.json`, `enrichment_plan.json`.
- Handoff: `{run_id}_handoff.json`.
- Campos que necesita para secuencias: `person.full_name`, `role`, `email`, `email_status`, `linkedin_url`, `language`, pain points, evidencia, score y las columnas `segment_*`.
- El teléfono, si existe, va en `phones[0].e164` con `line_type` y `phone_source`.

Lead Gen no redacta asuntos, cuerpos ni copys. El agente de email parte de hechos ya citados en la fila.

### Social Content bot

Recibe el contexto público de la cuenta, no la libreta de correos como canal principal.

- Resumen y servicios de la web, URL de carreras, roles abiertos y si la empresa está contratando.
- Titular, about y hasta cinco posts del decisor o de la empresa, más las URLs sociales que el crawl haya visto.
- Esas columnas viven en `05_enriched.csv` y, en la hoja estandarizada, en las extensiones B2B y en `Sources & method`.

Lead Gen no llama al bot. Deja los artefactos. El bot no debe lanzar un segundo crawl de las mismas URLs si la fila ya trae el fragmento y la fecha de recogida.

### Alineación con `lead_record.schema.json`

`schemas/lead_record.schema.json` es el contrato compartido entre agentes, copiado del archivo canónico. Los CSV de etapa siguen usando nombres planos (`company_name`, `decision_maker_email`, …) porque así los escribe el embudo. `agent/utils/lead_record.py` proyecta esas filas al contrato y valida cada registro emitido. El paso `export` del arnés, `scripts/export_lead_records.py` y `agent/stages/report.py` escriben `lead_records.jsonl`. La hoja de presentación usa las rutas del contrato como cabeceras, para que Email y Social Content lean una sola forma venga el lead de un pipeline B2B, de un portal o de un negocio local.

| Ruta del contrato | Columna plana que escribe el embudo hoy |
|---|---|
| `lead_id` | `lead_id` |
| `client_id` | `client_id` en `campaign.json` / `sender` (no siempre es columna del CSV) |
| `lead_type` | `campaign_type`: `company_outreach` o `talent_search` |
| `company.name` | `company_name` |
| `display_name` | `company_name_humanized` |
| `website` | `website` |
| `industry` | `industry` |
| `location` | `location` |
| `generic_email` | `company_generic_email` |
| `person.full_name` | `decision_maker_name` (talento: `full_name`) |
| `role` | `decision_maker_title` |
| `email` | `decision_maker_email` |
| `email_status` | `decision_maker_email_status` |
| `linkedin_url` | `decision_maker_linkedin` |
| `phones[0].e164` | `decision_maker_direct_phone` o `decision_maker_mobile_phone`, normalizado a E.164 en la hoja |
| `line_type` | Columna de presentación (móvil, fijo, centralita) |
| `phone_source` | `apollo` cuando el reveal o el webhook aportan el número |
| `source.system` | `lead_source` (`apollo`, `apify`, `manual`) más el id de `seed_sources.json` |
| `collected_at` | `scraped_at` / `enriched_at` |
| `confidence` | Derivada de `lead_score` e `icp_match_score`; no es un tercer score oculto |
| `language` | `outreach_language` cuando la etapa lo ha rellenado |
| `consent.lawful_basis` | Columna de presentación. La base jurídica la fija el operador de la campaña, no el crawler |
| `suppression_checked` | Verdadero cuando la fila ha pasado `Dedup` y `ContactDedup` |
| `status` | `enrichment_status` y, en la hoja, el estado de outreach |
| `notes` | `qualification_notes` |

Al publicar, se copian los valores planos a las rutas del contrato. No se inventan emails ni teléfonos para rellenar una ruta vacía.

## 6. Esquema estandarizado de presentación en Google Sheets

### Por qué una forma común, con sitio para cada vertical

Email, Social Content y el CRM tienen que encontrar el mismo dato en la misma columna aunque el origen cambie: una empresa B2B con decisor, un anuncio de portal, un negocio de Maps o una sociedad publicada en el BORME. Si cada campaña inventa sus cabeceras, el agente siguiente rompe o mezcla campos.

La flexibilidad no está en renombrar el núcleo. Está en tres sitios:

- Columnas de extensión a la derecha del núcleo, solo las del arquetipo de esa campaña.
- La pestaña `Notes / Strategy`, donde el operador escribe canal, exclusiones e hipótesis.
- Los `extracts` de `enrichment_plan.json`, que añaden columnas de esa campaña sin cambiar las compartidas.

Una campaña de pipeline B2B deja vacías las columnas `listing.*`. Una campaña de portal deja vacíos el hiring y el lead score. Las celdas vacías son válidas. Inventar un cero o un email genérico para “completar” la fila no lo es.

### Pestañas estándar

Un libro de entrega por campaña, con estas cinco pestañas en este orden. Las pestañas operativas (`Dedup`, `ContactDedup`, auditoría por etapa, `Seeds` / `Enriched` / `Batch Log`) siguen existiendo para el operador y no sustituyen a este libro.

| Pestaña | Una fila es | Qué guarda |
|---|---|---|
| `Leads` | Un `lead_id` | Núcleo del contrato más las extensiones del arquetipo. Es la pestaña que los agentes leen primero. |
| `Contacts` | Una persona | El bloque `person.*`, email, LinkedIn, teléfonos y `lead_id` de la cuenta. Hoy el embudo de empresa entrega un decisor por lead; la pestaña admite más de una persona cuando una pasada posterior las añada. |
| `Outreach / CRM` | Un `lead_id` en un canal | `status`, canal (email, LinkedIn, teléfono, CRM), columnas `segment_*`, `suppression_checked`, fecha de entrega. Aquí no se pega el copy. |
| `Sources & method` | Un `lead_id` | `source.system`, consulta o método en forma genérica, actor o API, `collected_at`, `confidence`, archivo de etapa. Sirve para citar la evidencia sin abrir `data/`. |
| `Notes / Strategy` | Una campaña, o una nota por segmento | ICP en lenguaje llano, canal elegido, exclusiones, idioma, qué extensión de columnas usa el arquetipo. La escribe el operador. |

La ruta legacy `write_leads_to_sheet` sigue escribiendo la pestaña operativa `Leads` con columnas planas, para no romper las exportaciones existentes. El exportador estandarizado (`agent/utils/standard_sheet.py`) escribe las cinco pestañas con cabeceras del contrato. `--demo` produce esos CSV/XLSX sin red. `STANDARD_SHEET_EXPORT=1` añade esas pestañas a un libro de Google sin sustituir la hoja plana legacy.

### Columnas núcleo

Van en `Leads` de la columna A hacia la derecha, en este orden, una a una con `lead_record.schema.json`.

| Columna | Contenido |
|---|---|
| `lead_id` | Identificador estable de la fila. Si el CSV ya lo trae, se conserva. |
| `client_id` | Identificador interno del cliente dueño de la campaña. Sin el nombre comercial en el repo público. |
| `lead_type` | `company`, `person`, `listing` o `local_business`, acorde al arquetipo. |
| `company.name` | Razón o nombre comercial de la cuenta. |
| `display_name` | Nombre legible para la hoja y para el asunto. En empresa, la forma humanizada. En un anuncio, el título del anuncio. |
| `website` | Web canónica con esquema. Vacía solo si el arquetipo no tiene dominio (entonces `listing.url` o la URL de Maps cubren el enlace). |
| `industry` | Sector o categoría. En Maps es la categoría del lugar. |
| `location` | Ubicación principal en texto (ciudad, región, país). |
| `generic_email` | Buzón de rol de la empresa, si aparece. No cuenta como email de decisor. |
| `person.full_name` | Nombre de la persona. Vacío en un anuncio o un negocio local sin decisor. |
| `role` | Cargo. |
| `email` | Email personal revelado. Obligatorio para dar por contactable un lead de empresa. |
| `email_status` | Estado que devolvió la fuente (`verified`, `extrapolated`, u otro valor de Apollo). |
| `linkedin_url` | LinkedIn del decisor devuelto por Apollo en el embudo de empresa. |
| `phones[0].e164` | Primer teléfono en E.164. |
| `line_type` | `mobile`, `landline` o `switchboard`. |
| `phone_source` | Quién aportó el número: `apollo`, `website`, `maps`. |
| `source.system` | Sistema de origen: `apollo`, `apify`, `manual`, `maps`, `serp`, `portal`, `borme`. |
| `collected_at` | Fecha y hora UTC de la recogida. |
| `confidence` | Confianza de 0 a 100 alineada con el score de la etapa, o vacía si esa etapa no puntúa. |
| `language` | Idioma de outreach (`es`, `en`, …). |
| `consent.lawful_basis` | Base jurídica que el operador asigna a la campaña (interés legítimo, consentimiento, u otra que corresponda). El crawler no la infiere. |
| `suppression_checked` | `true` / `false`. `true` cuando dominio y contacto han pasado los registros de supresión. |
| `status` | `new`, `delivered`, `suppressed`, `rejected`, `needs_review`. |
| `notes` | Nota corta de cualificación o de QA. Sin pegar el markdown interno de la campaña. |

`Contacts` repite `lead_id`, `person.full_name`, `role`, `email`, `email_status`, `linkedin_url`, `phones[0].e164`, `line_type`, `phone_source` y `language`.

`Outreach / CRM` repite `lead_id`, `status`, `suppression_checked` y añade canal, prioridad de segmento y fecha de entrega.

`Sources & method` repite `lead_id`, `source.system`, `collected_at`, `confidence` y añade el método (por ejemplo `google_maps`, `google_search`, `csv_ingest`, `linkedin_companies`) y el nombre del CSV de etapa.

### Extensiones opcionales por arquetipo

Se añaden a la derecha del núcleo en `Leads`, y solo el bloque del arquetipo. El nombre de la columna es estable para que el agente pueda ignorar las que no usa.

#### Pipeline B2B

Cubre un SaaS B2B o un pipeline de recruitment: la cuenta es una empresa y el contacto es un decisor. El embudo de empresa ya rellena estas señales en el CSV de etapa.

| Columna | De dónde sale hoy |
|---|---|
| `company_size` | Semilla o enriquecimiento de organización. `0` en la firmografía de una semilla Google significa desconocido, no una empresa de cero personas. |
| `founded_year` | Enriquecimiento de organización. |
| `company_is_hiring` | `yes`, `no` o vacío. |
| `website_is_hiring` | Sonda de carreras. |
| `website_open_roles` | Títulos vistos en la web o tras un salto al ATS. |
| `company_open_jobs_count` | Conteo opcional de empleos. |
| `company_open_jobs_summary` | Resumen corto de esos empleos. |
| `icp_match_score` | Match determinista. |
| `lead_score` | Solapamiento de keywords, con impulso de hiring si el modo es `hiring_first`. |
| `pain_points` | `solvable_pain` / pain points frente a los servicios del sender. |
| `pain_evidence` | Frase o URL interna de la evidencia. |
| `qa_flags` | Contenido de `07_qa_flags.csv`. |

#### Anuncios y portales

Cubre un portal inmobiliario u otro tablón de anuncios. La unidad es el anuncio, no el dominio de una inmobiliaria. Estas columnas no las rellena el embudo de empresa; permanecen vacías en una campaña B2B.

| Columna | Contenido |
|---|---|
| `listing.portal` | Nombre genérico del portal o del tipo de tablón. |
| `listing.listing_id` | Id del anuncio en ese portal. |
| `listing.url` | URL canónica del anuncio. |
| `listing.sale_price` | Precio de venta, número, sin texto de moneda mezclado. La moneda va en `notes` o en una columna `listing.currency` si hace falta. |
| `listing.monthly_rent` | Alquiler mensual, mismo criterio. |
| `listing.municipality` | Municipio. |
| `listing.zone` | Zona o barrio. |
| `listing.advertiser` | Nombre del anunciante. |
| `listing.advertiser_type` | `agency`, `private`, `developer` u otro valor cerrado. |
| `listing.in_range` | `true` / `false`: el precio cae en el rango definido en el ICP de esa campaña. |
| `listing.evidence_snippet` | Fragmento corto que justifica precio, zona o tipo. Sin copiar la ficha entera. |

#### Negocio local, Google Maps y BORME

Cubre un comercio o una sociedad local. Maps entra por Apify `compass/crawler-google-places`. Hoy la semilla que persiste el pipeline guarda nombre, web, categoría y dirección (`industry` y `location`). El resto de este bloque es de presentación: se rellena cuando la recogida de ese arquetipo lo trae, y se deja vacío en un pipeline B2B.

| Columna | Contenido |
|---|---|
| `maps_url` | URL de la ficha de Google Maps. |
| `rating` | Valoración numérica de la ficha. |
| `review_count` | Número de reseñas. |
| `social_profiles` | Redes públicas del negocio, separadas por espacio o en celdas `social_*` si hay más de una. |
| `chain` | `true` / `false` si la ficha indica una cadena. |
| `cnae` | Código CNAE cuando la fuente es un registro mercantil, no Maps. |
| `borme_date` | Fecha de la publicación BORME. |
| `capital` | Capital social publicado. Número, sin mezclar la moneda en la misma celda. |

## Cambios

Cada pull request que edite este archivo añade una fila arriba, con la fecha y un resumen de una línea. La más reciente va primero. Las filas antiguas no se reescriben.

| Fecha | Cambio |
|---|---|
| 23 dic 2026 | Etapa 0 de recogida de datos del cliente / intake formalizada como puerta del paquete de campaña revisado, antes de `seed_scrape → enrich → score → dedupe → export`. |
| 22 dic 2026 | Exportación canónica `lead_record.schema.json` y exportador estandarizado de 5 pestañas implementados. |
| 22 dic 2026 | Arnés implementado: pasos en código, adaptador de proveedores, esquemas estrictos, tope de tool calls y controles en el dashboard. |
| 22 dic 2026 | Versión en inglés (`lead-gen-workflow.en.md`) y enlaces cruzados con el documento en español. |
| 22 dic 2026 | Arnés agnóstico de plataforma con esquemas estrictos, límite duro de tool calls y enfoque de ahorro por lead. |
| 21 dic 2026 | Documento editable en el repositorio y esquema estandarizado de Google Sheets. |
| 14 dic 2026 | Versión inicial de diagramas del flujo Lead Gen. |
