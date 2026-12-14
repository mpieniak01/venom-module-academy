# Przygotowanie zdalnego hosta Academy

Przygotuj dwa osobne, czyste checkouty Git na zaufanym hoście SSH Linux amd64 z
NVIDIA. Przypnij Academy i wspierany checkout Venoma pełnymi 40-znakowymi SHA.
Academy dostarcza worker, kontroler i pliki zależności. Venom dostarcza wspólne
ustawienia, dopuszczanie GPU i rejestr zasobów. Zachowaj istniejący rejestr
dopuszczenia GPU, jeżeli na hoście działają także inni konsumenci Venoma.

## Granite, Gemma 4 i FunctionGemma

Wejdź do przypiętego checkoutu Academy. Polecenie poniżej drukuje plan i
weryfikuje wersjonowane źródła bez instalowania pakietów lub inicjowania hosta.

```bash
cd /workspace/academy
python3 -m venom_module_academy.training.scripts.remote_training_host.prepare \
  --commit "$ACADEMY_SHA" --core-root /workspace/venom --core-commit "$VENOM_SHA" \
  --uv /usr/local/bin/uv --snapshot /workspace/models/"$MODEL_REVISION"
```

Ustaw MODEL_REVISION na przypiętą rewizję lub podaj rzeczywistą ścieżkę.
Wskaż istniejący katalog modelu razem z `model-source.json`, zawierającym dotychczasowe
potwierdzenie pochodzenia i sumy SHA-256. Dla Gemma 4 dodaj
`--model-profile /workspace/profiles/variant.json`, dla FunctionGemma
`--functiongemma`. Domyślny model to Granite. Zamiast `--uv` można wskazać
`--python /path/to/python3.14` w dokładnej wersji 3.14.8.

Po sprawdzeniu planu dodaj `--apply`. Polecenie instaluje pakiety z hashowanych
plików blokad w osobnym środowisku, weryfikuje zastany snapshot w jego obecnym
katalogu, zapisuje pin hosta i publikuje wrapper
`/workspace/data/remote-training/rpc-python`. Możesz zmienić katalog i wspólną
bazę dopuszczenia przez `--root` i `--admission-db`. Provisioning nie uruchamia
treningu. Rzeczywista kwalifikacja GPU jest oddzielnym etapem.

W zaufanej konfiguracji SSH wskaż wynikowe `remote_python` jako interpreter.
Jeśli kontroler prosi o checkout i jego commit, podaj checkout Academy i jego
SHA. Plik `host.json` na VM nadal przechowuje ścieżkę do checkoutu Venoma dla
rzeczywistej biblioteki hosta.

## Eksperymenty tekstowe i kwalifikacja sandboxa

Uruchom preflight na hoście z wcześniej załadowanym, przypiętym obrazem Docker:

```bash
/workspace/data/remote-training/rpc-python \
  -m venom_module_academy.training.scripts.remote_training_host.check_sandbox \
  --cases /workspace/benchmarks/dialogue/manifest.json
```

Obie kontrole, zapisywalna i tylko do odczytu, muszą uzyskać wynik PASS.
Do tekstowych kampanii Omni użyj istniejącego snapshotu Omni i oddzielnego
środowiska z modułu `venom_module_academy.training.scripts.academy.omni_remote_host`.
Profile eksperymentów wskazują faktyczne ścieżki `snapshot` i `training_venv`.
Strategia Optuna wymaga osobnego `.venv-optuna` w checkoutcie Academy oraz
`venom_module_academy/training/locks/requirements-optuna.txt`.

Kontroler Gemma Vast uruchom z checkoutu Academy, w którym dostępny jest
przypięty commit zdalnego kodu. Przy użyciu pakietu wheel wskaż ten checkout
przez `VENOM_ACADEMY_WORKER_REPO`, aby kontroler mógł zweryfikować bloby
rewizji. Kontroler nadal może sprawdzić stare piny zapisane w checkoutcie
Venoma.

## Wznowienie rozpoczętej pracy

Użyj istniejącego hosta, tego samego katalogu jobów, repozytorium i SHA z
zapisanej konfiguracji, wraz z dotychczasowym `rpc-python`. Kontroler Academy
używa tej samej wersji protokołu i nazw poleceń SSH. Nowy launcher obsługuje
je również na nowej instalacji. Zmiana repozytorium lub SHA między etapami
zmieni tożsamość przypiętego jobu. Nowy provisioning wykrywa istniejącą
konfigurację legacy i pozostawia jej środowisko oraz stan nienaruszone.

## Porównania i profile Granite

Bieżące polecenia uruchamiaj przez moduł
`venom_module_academy.training.scripts.granite_operator`, np.
`python -m venom_module_academy.training.scripts.granite_operator.comparison --help`.
`venom-academy-granite-experiments evaluation-commands` wypisuje polecenia używające
tego samego pakietu. Jeśli potrzebujesz audytu pochodzenia korpusu, uruchom
`audit_data` z czystego, przypiętego checkoutu Academy.

Domyślne przepisy Granite są dostarczane w `venom_module_academy/training/profiles`.
Parametry `--profile`, `--config` lub odpowiednio `GRANITE_PROFILE` nadal przyjmują
jawne ścieżki do istniejącej konfiguracji w zatwierdzonej lokalizacji operatora.
Katalogi danych, źródłowy snapshot modelu i adapter wskazuj w miejscu, w którym
już istnieją. Politykę kwalifikacji ofert Vast utrzymuje
`config/granite_operator_host.json` w Venomie.

`remote_comparison` kieruje to samo wywołanie SSH do przypiętego historycznego
workera albo do nowego dispatchera `rpc-python`, który wybiera pakiet Academy.
Przerwaną serię porównań z zapisaną sumą starszych źródeł wznów z checkoutu
odpowiadającego zapisanej tożsamości. Nowy pakiet zapisuje sumy własnych źródeł.
