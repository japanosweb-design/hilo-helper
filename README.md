# HiLo Helper

Windows app that reads the Higher or Lower mode of MADFUT 27 from your mirrored phone and shows whether the next
card is likely **higher**, **lower** or worth a **skip**. It only looks at the screen: it never taps the game.
In English, Portuguese and Spanish.

**[Download and instructions](https://nuccig.github.io/hilo-helper/)** ·
[Send your bug](https://github.com/nuccig/hilo-helper/issues/new/choose)

Unofficial project, not affiliated with or endorsed by MADFUT, EA or any club or league. Outside help may go against
the game's rules; using it is your decision.

## How it decides

- Rules used: the next card never ties, is never a goalkeeper and is never from a women's league.
- Among the cards that match the three clues, it adds up how many are above and below the current stat. Cards the game
  draws more often weigh more (`pesos` in `config.json`).
- With few matching cards the percentage is pulled toward the overall rate, and it never goes above 99%, because a new
  card may be missing from the data.

Card data and images come from the fan site [madfutdata.com](https://madfutdata.com) and the public addresses it uses.
The rules and starting weights come from the community helper at madfuthigherlower.netlify.app.

## Development

Needs Windows and Python 3.14.

```bat
instalar.bat                 creates .venv, installs the libraries, downloads the cards (about 50 MB)
iniciar.bat                  runs the app
iniciar.bat --imagem x.png   reads a saved screenshot and prints the result
iniciar.bat --listar-janelas lists window titles
atualizar_dados.bat          downloads new promos (--tudo: everything)
.venv\Scripts\python -m hol.testes
```

| Path | What it is |
|---|---|
| `projeto.json` | repository, site, Buy Me a Coffee and bug form links |
| `hol/idiomas/`, `site/idiomas/` | every text of the app and of the site, one file per language |
| `hol/` | the app: `visao` reads the screen, `motor` does the math, `painel` draws the window, `rede` updates |
| `empacotar/` | PyInstaller and Inno Setup files |
| `site/` | the landing page, plain HTML, CSS and JS |

The installed app keeps cards, settings and a text log in `%LOCALAPPDATA%\HiLo Helper`. It saves no screenshots.

To preview the site: `copy projeto.json site\` and `python -m http.server -d site`.

### Links (`projeto.json`)

- `BMC_URL`: your Buy Me a Coffee page. Releases and the site refuse to publish while it says `CHANGE_ME`.
- `BUG_FORM_URL`: optional anonymous form. `{version}`, `{os}` and `{language}` are replaced in the link, so a Google
  Forms prefilled link works. While it is empty, the button is hidden.

### New cards

Actions → **Cards** → Run workflow. Installed apps notice the new package the next time they open.

### New version

1. Change `VERSAO` in `hol/__init__.py` and merge it.
2. `git tag v1.0.1 && git push <remote> v1.0.1` (the tag must match `VERSAO`).
3. The Build workflow tests, builds the installer and creates a **draft** release. Review it and click Publish.

The Cards workflow must run once before the first release. The download link always points to the latest published release.

## License

[MIT](LICENSE) for the code. The fonts in `site/fontes` use the SIL Open Font License. Card data, names and images belong
to their owners.
