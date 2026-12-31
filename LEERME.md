# News Run en newsrun.vistraadvisors.com (GoDaddy)

## Piezas
| Pieza | Qué hace |
|---|---|
| `index.html`, `assets/`, `data/`, `word/` | El sitio estático (la edición del día, el histórico, el Word) |
| `engine/newsrun.py` | Arma la edición: investiga con la API de Claude **o** recibe un borrador ya investigado (`--from-draft`), valida, quita duplicados, actualiza el índice y los supuestos macro, y genera el Word |
| `engine/deploy.py` | Sube por FTPS/SFTP/FTP solo lo que cambió (el índice va de último) |
| `.github/workflows/deploy.yml` | Publica en GoDaddy cada vez que cambia el repositorio |
| `.github/workflows/news-run.yml` | 4:30 a. m.: edición con la API de Claude (solo si la variable `NEWSRUN_ENGINE` = `api`) |

## Motor de IA (elige uno)
- **A. Tarea programada de Claude en la nube** (incluida en el plan de Claude, sin costo adicional): usa `Instrucciones tarea nube.md`, lee la configuración del Excel, escribe `draft.json`, ejecuta `newsrun.py --from-draft` y hace push; el push publica en GoDaddy.
- **B. API de Claude** en GitHub Actions: secreto `ANTHROPIC_API_KEY` y variable `NEWSRUN_ENGINE=api`.

## Secretos (GitHub → Settings → Secrets and variables → Actions)
| Secreto | Valor |
|---|---|
| `DEPLOY_PROTOCOL` | `ftps` (o `ftp` si GoDaddy no acepta TLS) |
| `DEPLOY_HOST` | servidor FTP de cPanel (p. ej. `ftp.vistraadvisors.com` o la IP del hosting) |
| `DEPLOY_USER`, `DEPLOY_PASSWORD` | la cuenta FTP creada solo para la carpeta del subdominio |
| `DEPLOY_DIR` | vacío si la cuenta FTP ya abre en la carpeta del subdominio |
| `CONFIG_XLSX_URL` | (solo para un motor en la nube) enlace de descarga directa del Excel «Configuración News Run» |
| `ANTHROPIC_API_KEY` | solo para la opción B |

## Pruebas locales
- `python engine/newsrun.py --site . --dry-run` prueba el flujo sin IA.
- `python engine/deploy.py --site . --all` sube todo el sitio.

## Configuración
Los editores invitados cambian temáticas y países en el Excel «Configuración News Run» (SharePoint). El botón «Editar configuración» del sitio abre ese Excel (`data/site.json`). La tarea diaria lee el Excel y publica la versión pública (sin enfoque ni fuentes) en `data/config.json`.
