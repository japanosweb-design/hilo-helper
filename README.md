# HiLo Helper

**Higher or Lower in MADFUT 27, answered at a glance.** HiLo Helper reads the round from your mirrored phone, checks the
three clues against more than 21,000 cards and shows a color: green for higher, blue for lower, yellow for skip.

[![HiLo Helper showing Higher beside a phone with a made-up round](site/previa.png)](https://nuccig.github.io/hilo-helper/)

### [Download for Windows](https://github.com/nuccig/hilo-helper/releases/latest/download/HiLo-Helper-Setup.exe)

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/nuccig)

Free, no ads, no account. Windows 10 or 11, 64-bit, about 90 MB.
[Illustrated instructions](https://nuccig.github.io/hilo-helper/) in English, Português, Español and Deutsch.

## What it does

- Says Higher or Lower only when every possible card is on that side.
- When the cards are split, tells you to skip and gives you the best guess with its percentage.
- Counts your skips and tells you when to use one.
- Sums up each run when it ends and keeps your stats: points, streaks and averages.
- Waits for all the clues before answering, usually about a second, so the answer doesn't change on you.
- Works in English, Portuguese, Spanish and German.
- Downloads new cards by itself and updates in one click.
- Only looks at the picture of your phone on the PC. You make every tap: it doesn't touch the game or your phone.

## Install

1. [Download the installer](https://github.com/nuccig/hilo-helper/releases/latest/download/HiLo-Helper-Setup.exe) and open it.
2. Windows will probably show a blue warning, because the app isn't signed with a paid certificate. Click **More info**,
   then **Run anyway**. Only do this if you downloaded it from this page or from the site.
3. Follow the short guide that opens. There's also a demo with made-up rounds, so you can try it without a phone.

No "Run anyway" button? Your PC has Smart App Control turned on, which blocks every unsigned app. We don't recommend
turning it off just for HiLo Helper.

## Connect your phone

| | How |
|---|---|
| **iPhone** | Open [AirMirror Pro](https://apps.microsoft.com/detail/9PNB5DCZS125) on the PC. On the iPhone, on the same Wi-Fi, open Control Center, tap Screen Mirroring and choose the PC. |
| **Android** (experimental) | Turn on USB debugging, connect the cable and open [scrcpy](https://github.com/Genymobile/scrcpy/blob/master/doc/windows.md). Not tested with the game yet. |

Keep the phone window open. Other windows can cover it, but don't minimize it.

## Good to know

- **Unofficial.** Not affiliated with or endorsed by MADFUT, EA or any club or league.
- **Your call.** Outside help may go against the game's rules, so the decision to use it is yours.
- **Private.** The reading happens on your PC and no picture of your phone is saved. The app only goes online to look for
  new cards and new versions on GitHub.
- **Not magic.** A new card may be missing from the data, and a 90% guess still misses one time in ten.

## Help and support

- What changed in each version: [CHANGELOG.md](CHANGELOG.md).
- Something went wrong? [Send your bug](https://github.com/nuccig/hilo-helper/issues/new/choose), or use Menu → Send your
  bug in the app, which fills in your version and system.
- Did it help you? A coffee pays for the time spent keeping the cards up to date.

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/nuccig)

## How it decides

- The next card never ties, is never a goalkeeper and is never from a women's league.
- Among the cards that match the three clues, it adds up how many are above and below the current stat. Cards the game
  draws more often weigh more (`pesos` in `config.json`).
- All of them on one side: Higher or Lower. Split, or a clue had to be ignored: Skip, with the heavier side as the guess.
- With few matching cards the percentage is pulled toward the overall rate, and it never goes above 99%, because a new
  card may be missing from the data.

Card data and images come from the fan site [madfutdata.com](https://madfutdata.com) and the public addresses it uses.
The rules come from the community helper at madfuthigherlower.netlify.app. The weights were fitted on real rounds.

## Development

Needs Windows and Python 3.14.

```bat
instalar.bat                 creates .venv, installs the libraries, downloads the cards (about 50 MB)
iniciar.bat                  runs the app
iniciar.bat --imagem x.png   reads a saved screenshot and prints the result
iniciar.bat --listar-janelas lists window titles
iniciar.bat --gravar         development only: also saves screens and readings to debug/
atualizar_dados.bat          downloads new promos (--tudo: everything)
.venv\Scripts\python -m hol.testes
```

| Path | What it is |
|---|---|
| `projeto.json` | repository, site, Buy Me a Coffee and bug form links |
| `hol/idiomas/`, `site/idiomas/` | every text of the app and of the site, one file per language |
| `hol/referencias/` | crests the card data gets wrong, cropped from the game. They ship with the app |
| `hol/` | the app: `visao` reads the screen, `motor` does the math, `painel` draws the window, `rede` updates |
| `empacotar/` | PyInstaller and Inno Setup files |
| `testes/dicas/` | clue circles cropped from real rounds, used by `hol.testes` (never full screenshots) |
| `site/` | the landing page, plain HTML, CSS and JS |

The installed app keeps cards, settings, your run history (`registros\runs.csv`) and a text log in `%LOCALAPPDATA%\HiLo Helper`. It saves no screenshots.

To preview the site: `copy projeto.json site\` and `python -m http.server -d site`.

### Links (`projeto.json`)

- `BMC_URL`: the Buy Me a Coffee page, also linked in this README and in
  `.github/FUNDING.yml` (the Sponsor button). `hol.testes` fails if they differ. Releases and the site refuse to publish while it
  says `CHANGE_ME`.
- `BUG_FORM_URL`: optional anonymous form. `{version}`, `{os}` and `{language}` are replaced in the link, so a Google
  Forms prefilled link works. While it is empty, the button is hidden.

### New cards

Actions → **Cards** → Run workflow. Installed apps notice the new package the next time they open.
It takes about a minute. The source site sometimes ignores GitHub's servers: if the run fails, run it again.

### New version

1. Change `VERSAO` in `hol/__init__.py`, add the version to `CHANGELOG.md` and to the site (`novidades` in `site/`), and merge it.
2. `git tag v1.0.1 && git push <remote> v1.0.1` (the tag must match `VERSAO`).
3. The Build workflow tests, builds the installer and creates a **draft** release. Review it and click Publish.

The Cards workflow must run once before the first release. The download link always points to the latest published release.

## License

[MIT](LICENSE) for the code. The fonts in `site/fontes` use the SIL Open Font License. Card data, names and images belong
to their owners.
