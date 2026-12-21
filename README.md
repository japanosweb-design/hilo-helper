# Ajudante do Higher or Lower — MADFUT 27

App local: lê a tela do iPhone espelhada no PC e mostra **Acima**, **Abaixo** ou
**Pular**, com a confiança em % quando não é certeza. Ele só olha a tela; não toca no jogo nem no celular.

## Passo a passo

### 1. Instalar (uma vez)

1. Tenha o **Python 3.10 ou mais novo** (`python --version`). Se faltar: `scoop install python`.
2. Dê dois cliques em **`instalar.bat`**. Ele cria o ambiente `.venv`, instala as bibliotecas e baixa a base
   (~21 mil cartas, ~50 MB na primeira vez) e ~950 imagens pequenas (escudos, bandeiras, ligas, tipos de carta).

### 3. Espelhar o iPhone numa janela

O Windows não recebe AirPlay sozinho; o receptor **AirMirror Pro** já foi instalado pela Microsoft Store
(espelhar é gratuito).

1. Abra o AirMirror Pro no PC e deixe aberto (se o Firewall perguntar, permita em redes privadas).
2. No iPhone, no mesmo Wi-Fi: *Central de Controle → Espelhar Tela →* escolha o PC.
3. Maximize a janela do AirMirror (testado assim, com o celular em ~590 px de largura).
4. O ajudante procura uma janela com `AirMirror` no título e acha o celular dentro dela sozinho. Se a janela do espelhamento tiver outro nome,
   rode `iniciar.bat --listar-janelas` e ponha um trecho do título em primeiro lugar em
   `config.json → captura → titulo_janela`.

Deixe a janela do celular aberta (não minimizada) e com uns 800 px de altura ou mais. O ajudante tenta ler a
janela direto do Windows, o que funciona mesmo com outra janela por cima; se o programa de espelhamento não
permitir, ele passa a fotografar a tela e aí a janela precisa ficar **visível** (o `debug\rodadas.csv` mostra
qual modo está valendo na coluna `captura`: `direta` ou `tela`).

(Android: `scoop install scrcpy adb`, Depuração USB ligada e `espelhar_android.bat`, que já abre a janela
com o título `MADFUT`.)

### 4. Jogar

1. Rode **`iniciar.bat`**. Aparece uma janelinha que fica sempre por cima; arraste para o lado da janela do celular.
2. Abra o Higher or Lower no iPhone. A cada rodada a janelinha mostra:
   - o que fazer, pela cor do painel: **verde = Acima**, **azul = Abaixo**, **amarelo = Pular**;
   - a **%** e a barra de confiança. Elas somem quando é **certeza** (todas as cartas que batem com as dicas ficam
     do mesmo lado) e quando o melhor é **Pular** (confiança abaixo de `limiar_pular`);
   - as dicas que ele leu, com o logo de cada uma, para você conferir com o celular num relance;
   - avisos na faixa de baixo (ex.: dica não reconhecida).
3. **S** (ou o botão *Salvar print*) guarda um print em `debug/`; **Esc** fecha.
   Quando ele não consegue ler as dicas (ou não reconhece uma, ou nenhuma carta bate com elas), salva sozinho um
   print por rodada em `debug/semdicas_*.png` (guarda os 40 últimos).
   As animações respeitam *Configurações → Acessibilidade → Efeitos visuais* do Windows.

Tudo o que ele lê, decide e erra fica em `debug/ajudante.log`. Se uma leitura sair errada sem ele perceber, aperte
**S** na hora e me mande o print de `debug/` junto com o log e `debug/ultimo.jpg`
(a imagem mostra em caixas o que foi lido e, em cada dica, o que foi reconhecido).
Para reanalisar um print com calma: `iniciar.bat --imagem debug\captura_XXXX.png`.

### 5. Atualizar as cartas

Quando sair promoção nova, rode **`atualizar_dados.bat`** (rápido; só refaz a parte de promoções e imagens).
`atualizar_dados.bat --tudo` baixa de novo também a base grande.

## Como a conta é feita

- Regras do modo usadas: a próxima carta **nunca empata**, **nunca é goleiro** e **nunca é de liga feminina**.
- Das cartas que batem com as três dicas (tipo de carta, clube, liga, seleção ou posição), soma quantas têm o
  status acima e abaixo do valor atual. Cada carta entra com um peso: especiais ×2,58, ouro ×1, prata e
  bronze ×0,03, e ×1,11 por ponto de overall — o jogo sorteia mais cartas altas. São valores de partida
  publicados por um helper da comunidade; dá para mudar em `config.json → pesos`.
- Com poucas cartas possíveis a % é puxada um pouco para a taxa geral (`suavizacao`) e nunca passa de 99%,
  porque a base pode estar sem uma carta nova. Esse valor vai para o `debug/rodadas.csv`; na tela,
  se todas as cartas possíveis estão do mesmo lado, aparece só a resposta, sem %.
- Cada rodada fica registrada em `debug/rodadas.csv`, para você comparar a % com o que acontece e ajustar os pesos.

## Ajustes (`config.json`)

| Chave | Para quê |
|---|---|
| `salvar_debug` | `false` desliga os prints automáticos e o `ultimo.jpg` (o log continua) |
| `captura.modo` | `janela` (padrão), `regiao` (retângulo fixo da tela) ou `adb` (Android, print direto do aparelho) |
| `captura.titulo_janela` | trecho do título da janela do espelhamento, ou uma lista deles em ordem de preferência |
| `captura.regiao` | `[x, y, largura, altura]` quando o modo é `regiao` |
| `leitura.nota_minima` | nota mínima (0–1) para aceitar um escudo/bandeira; suba se ele "inventar", desça se não reconhecer |
| `leitura.threads_ocr` | núcleos usados na leitura (padrão 6). Mais nem sempre é melhor: com todos os 20 fica ~6× mais lento |
| `limiar_pular` | abaixo dessa confiança o painel manda pular |

Depois de mexer no código, `.venv\Scripts\python -m hol.testes` confere a conta e os vereditos em segundos.

## Se der problema

- **"não achei janela…"**: o título não bate. Veja `iniciar.bat --listar-janelas`.
- **"não achei as dicas"**: a janela está pequena, coberta, ou com moldura em volta — mande um print (tecla S).
- **Dica reconhecida errado**: aumente a janela do celular; se persistir, mande o print.
- **Falha ao baixar a base**: abra `https://madfutdata.com/27/json/realm27.json` no navegador, salve em
  `dados\cache\realm27.json` e rode `atualizar_dados.bat`.

## De onde vêm os dados

Cartas, nomes e imagens vêm do site de fãs madfutdata.com e dos endereços públicos que ele consulta.
A lista de regras e os pesos iniciais vêm do helper da comunidade em madfuthigherlower.netlify.app.

Usar ajuda externa pode não estar de acordo com as regras do jogo; fica a seu critério.
