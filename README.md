# brand-phishing-hunt

Workspace para um agente de código achar sites falsos que usam uma marca e entregar um relatório em HTML em que cada número abre a evidência que o sustenta.

O workspace traz as instruções (skills), os scripts e um caso de demonstração. Ele usa só fontes públicas e só olha as páginas suspeitas: não preenche formulário, não baixa arquivo e não testa falhas do site.

![Abertura do relatório de demonstração](examples/demo/preview.png)

## O que ele faz

1. **Procura candidatos em três fontes independentes.**
   - Variação de nome: o [dnstwist](https://github.com/elceef/dnstwist) gera erros de digitação e combinações da marca com palavras comuns em golpes. Os nomes são consultados no DNS público. As mesmas combinações são testadas em hospedagens gratuitas. Essa busca não depende de alguém ter denunciado o site.
   - Capturas públicas: busca no urlscan.io por nome e por impressão digital (título de página, caminho, backend). Acha kits em domínios sem a marca no nome.
   - Certificados emitidos: busca no crt.sh.
2. **Checa cada host uma vez.** Uma consulta de DNS e um pedido da página inicial, com data e hora. A data de registro e o registrador vêm de consulta pública (RDAP).
3. **Decide o destino de cada candidato.** Todo endereço que as buscas trouxeram entra no caso ou fica de fora com um motivo, e o relatório conta quantos ficaram de fora por motivo.
4. **O agente olha cada host.** Vê a imagem da captura de terceiros ou a própria página, uma vez e sem interagir. Só conta como confirmado o site em que a página foi vista, a marca está na página e há um pedido de login, pagamento, documento ou taxa. Cópia de estudo, formulário de vaga e página de outra marca não entram como golpe.
5. **Monta o relatório.** Um arquivo `.html` único, que abre direto do disco.
6. **Deixa um registro da execução.** Cada script anota o que rodou, quando e com que resultado, e o agente anota suas decisões. Um comando mostra a linha do tempo e aponta o que fugiu do método.

## O que o relatório tem

- Título com a conclusão, até quatro números e a ressalva do que foi visto de fato.
- Radar de todos os hosts em 3D, com versão 2D quando não há rede ou WebGL.
- Tabela de hosts com busca, filtros e ordenação.
- Painel por host com o que foi visto, a resposta bruta da checagem, o registro do domínio, as capturas e os links para a evidência em serviços de terceiros.
- Seções de resumo, busca proativa, fluxo do golpe, ativos, famílias, infraestrutura, sinais para detecção, prioridades, pendências e fontes.
- Um botão "Evidência" ao lado de cada número e de cada figura, que abre como foi medido, o comando e as linhas brutas.
- A lista do que a busca achou e ficou de fora, com o motivo de cada item.
- Um CSV com a lista de hosts.

Os números do texto não são digitados. Quem escreve usa marcadores como `{{n.confirmed_on}}`, e a montagem calcula cada um a partir dos arquivos brutos. Se o texto cita um número que os dados não sustentam, a montagem para.

O caso de demonstração está em [examples/demo/report.html](examples/demo/report.html). A marca, os endereços e as capturas dele são sintéticos.

## Requisitos

- Python 3.9 ou mais novo.
- Um agente de código que carregue skills no padrão [Agent Skills](https://agentskills.io) e tenha um navegador para olhar as páginas.
- Playwright, para o teste automático do relatório e para a captura de páginas.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## Como usar no Antigravity

O Antigravity lê `AGENTS.md` e a pasta `.agents/skills/` do workspace, então basta abrir esta pasta como projeto.

1. Copie `brand.example.json` para `brand.json` e preencha a marca, os domínios oficiais, as palavras-chave e as palavras que aparecem junto da marca nos golpes.
2. Peça ao agente, por exemplo: "procure sites falsos que imitam a marca do `brand.json` e monte o relatório". Ele carrega a skill `brand-phishing-hunt`, roda as buscas, olha cada candidato e depois usa a skill `evidence-report-site`.
3. O resultado fica em `cases/<marca>-<data>/report.html`, com o CSV ao lado.

Outros agentes que leem `AGENTS.md` e Agent Skills podem usar o mesmo workspace. Se o seu procura skills em outra pasta, aponte-o para `.agents/skills/`.

## Como rodar os scripts na mão

Os passos e os comandos estão em [.agents/skills/brand-phishing-hunt/SKILL.md](.agents/skills/brand-phishing-hunt/SKILL.md). Para montar e testar o caso de demonstração:

```bash
.venv/bin/python .agents/skills/evidence-report-site/scripts/build.py examples/demo
```

```bash
.venv/bin/pip install playwright && .venv/bin/playwright install chromium
```

```bash
.venv/bin/python .agents/skills/evidence-report-site/scripts/check.py examples/demo/report.html
```

## Estrutura

```text
AGENTS.md                          regras do agente: segurança, evidência, onde gravar
brand.example.json                 modelo da configuração da marca
.agents/skills/
  brand-phishing-hunt/             a busca: instruções, scripts e referência do método
  evidence-report-site/            o relatório: instruções, template, montagem e teste
  antislop/                        skill de terceiros com as regras de interface e de texto
examples/demo/                     caso sintético, com o relatório já montado
tests/                             testes das proteções da montagem (texto não confiável, links, contagens)
cases/                             seus casos, fora do git
```

## Limites

- A variação de nome só acha o que sai das palavras e dos TLDs configurados.
- A busca por impressão digital só acha páginas que alguém já escaneou em público. A busca anônima do urlscan não aceita curinga no começo do nome.
- O crt.sh fica lento e falha com frequência. O relatório mostra quantos padrões responderam.
- "Responde" quer dizer que o servidor devolve algo. Muitos kits mostram uma página vazia na raiz e guardam o golpe em outro caminho, que o workspace não procura.
- As capturas públicas só devolvem o que alguém já escaneou. O que ninguém denunciou aparece pela variação de nome e pelos certificados, e só vira confirmado depois de visto. Ver uma página roda os scripts dela em um navegador isolado nesta máquina, então isso é feito de propósito e não por padrão.
- O registro da execução só enxerga os scripts do workspace. Comando digitado à mão não aparece nele.
- A classificação de cada host é um julgamento de quem olhou a página. O relatório mostra a base de cada um para que outra pessoa possa conferir.

## Uso responsável

Feito para times de segurança, fraude e marca investigarem abuso da própria marca, ou de uma marca que os autorizou. As regras de [AGENTS.md](AGENTS.md) fazem parte do método: olhar sem interagir, um pedido por host, não publicar endereços em scanners e não incluir no relatório dados pessoais vistos em páginas de golpe. Casos reais ficam em `cases/`, que o git ignora.

## Créditos e licenças

- Este repositório: MIT, ver [LICENSE](LICENSE).
- [dnstwist](https://github.com/elceef/dnstwist), de Marcin Ulikowski: Apache-2.0. É instalado pelo `requirements.txt`, não está copiado aqui.
- [antislop](https://github.com/miqdadbadjuber/anti-slop), de Miqdad Badjuber: MIT. A skill principal está copiada sem alteração em `.agents/skills/antislop/`, com a licença e a origem em `NOTICE.md`. O template do relatório segue essas regras.
- [Three.js](https://threejs.org) r128: MIT. É carregado de CDN pelo relatório, com verificação de integridade.
- urlscan.io, crt.sh e os servidores RDAP dos registros de domínio são serviços públicos consultados pelos scripts. Respeite os termos e os limites de uso de cada um.
