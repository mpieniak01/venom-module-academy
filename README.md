# Academy dla Venoma

[Roadmapa PR 3A–4C](docs/roadmap-academy.md) opisuje pojedynczy najem, transfer, interwencje i [doszkalanie kompetencji](docs/kompetencje-jezykowe-pl.md) sprawdzane na zaślepkach.

[Plan wdrożenia zdalnej kampanii polskiego czatu](docs/polski-czat-kampania-zdalna.md) opisuje integrację kolejki, wykonawcy Gemmy i automatycznej oceny.

Academy jest opcjonalnym modułem Venoma do szkolenia modeli i adapterów. Obsługuje przygotowanie danych, trening lokalny i zdalny, wznowienia prób, ocenę jakości i rozliczenia kampanii. Venom obsługuje wspólny katalog oraz wybór, zgodność i uruchamianie modeli i adapterów w czacie.

## Wersja próbna

Moduł wymaga Venoma 1.11.0 z kontraktem modeli i zadań operatora z [PR #666](https://github.com/mpieniak01/Venom/pull/666). Do przejęcia Academy potrzebny jest również kandydat Venoma z PR 3. Uruchom próbę na izolowanej instalacji Venoma z osobnymi katalogami stanu. Host przygotowuje `app.state.academy_host_context` z ustawieniami, magazynami, menedżerem modeli i dostępem do kernela przed startem cyklu życia routerów. Proces Venoma z aktywnym kontrolerem Academy może mieć tylko jednego właściciela zleceń. Przy istniejącej instalacji lokalnego pracownika zachowaj `ACADEMY_USE_LOCAL_RUNTIME=true`. Dla prób na CPU ustaw także `ACADEMY_ENABLE_GPU=false`.

Umieść przypiętą rewizję tego repozytorium pod `modules/venom-module-academy` w katalogu Venoma. Z katalogu Venoma zainstaluj pakiet w środowisku hosta.

```bash
.venv/bin/python -m pip install ./modules/venom-module-academy
```

Dla profilu szkoleniowego istnieje osobna lista `requirements-academy.txt` w module. Zachowaj istniejące środowisko Pythona pracownika i konfigurację kontrolerów. Niezależny wheel zawiera backend oraz pliki wykonywane przez pracowników. Manifest i frontend są dostarczane w tym samym wydaniu repozytorium.

Do istniejącego `API_OPTIONAL_MODULES` dopisz `manifest:/ścieżka/do/venom/modules/venom-module-academy/module.json`. Backend włącz przez `ENABLE_ACADEMY=1`. Dostępność panelu z menu ustaw przez `NEXT_PUBLIC_FEATURE_ACADEMY=1`; po zmianie zbuduj konfigurację opcjonalnych modułów Web Venoma. Dotychczasowe adresy `/academy` i `/api/v1/academy/*` pozostają kontraktem. Przez krótki czas startu trasom treningowym odpowiada HTTP 503; diagnostyka modułu pokazuje stan inicjalizacji.

CI sprawdza pakiet i panel na przypiętej rewizji hosta. Zgodność 59 dotychczasowych adresów i 62 operacji API z Venomem sprzed przełączenia utrwala [kontrakt Academy v1](openapi/academy-v1.json). Test sprawdza też nową operację [przygotowania DEV96](docs/polski-czat-kampania-zdalna.md) przez `POST /api/v1/academy/experiments/campaigns/remote/text/{campaign_id}/prepare`.

## Wspólne pliki i podgląd przełączenia

Academy i Venom na jednym komputerze odczytują te same lokalne pliki. Udostępnienie zatwierdzonego wyniku wskazuje jego istniejącą ścieżkę. Wybór aktywnego adaptera należy do Venoma. Wymiana lub usunięcie kodu modułu nie jest operacją na danych.

- Historia treningów korzysta z `data/training/jobs.jsonl`. Pierwotne ścieżki obejmują rejestr uploadów pod `ACADEMY_TRAINING_DIR/uploads`, bazę prób `experiments/runs.sqlite3`, snapshoty prób i stan kampanii pod `experiments`.
- Dane użytkowników i wyniki konwersji zachowują `ACADEMY_USER_DATA_DIR` i `ACADEMY_CONVERSION_OUTPUT_DIR`. Samouczenie korzysta z `${STORAGE_PREFIX}/data/academy/self_learning`.
- Modele korzystają z `ACADEMY_MODELS_DIR`. Wspólny rejestr adapterów wskazuje `OMNI_NATIVE_TEXT_CATALOG_ROOT`. Nowe wpisy wskazują oryginalne checkpointy względem `OMNI_NATIVE_TEXT_ARTIFACT_ROOT`. Przy braku tej wartości punktem odniesienia jest katalog rejestru. Aktywny adapter Venoma używa `data/training/active_adapter.json`.
- Stan dostawców i rezerwacji pozostaje pod `${VENOM_RUNTIME_STATE_ROOT}/vast` i `${VENOM_RUNTIME_STATE_ROOT}/openrouter/academy-review-reservations`. Zachowaj też skonfigurowane katalogi audytu sędziów oraz ścieżki lokalnych pracowników i rejestrów wyników.
- Manifest deklaruje pliki historii, rejestru prób i nadzorcy w domyślnych lokalizacjach. Podgląd migracji uwzględnia efektywne ustawienia oraz katalogi z dynamicznymi nazwami kampanii i prób.

Z katalogu Venoma uruchom odczytowy podgląd ścieżek. W razie niestandardowej konfiguracji przekaż ustawienia efektywne przez powtarzane `--setting NAZWA=wartość`, w tym `ENVIRONMENT_ROLE`. Jeśli Venom ma skonfigurowany wspólny katalog natywnych adapterów, przekaż również `OMNI_NATIVE_TEXT_CATALOG_ROOT` i skonfigurowane `OMNI_NATIVE_TEXT_ARTIFACT_ROOT`. Podgląd uwzględni podkatalog `adapters`, zasób checkpointów i dotychczasowy plik wyboru adaptera. Po wstrzymaniu zapisu dodaj `--checksums`, aby porównać liczbę plików i ich SHA-256 bezpośrednio w dotychczasowych katalogach. Podgląd otwiera pliki w trybie odczytu. W istniejących katalogach zapisuje też sumy treści dowiązań symbolicznych i pomija ich cele.

```bash
.venv/bin/python -m venom_module_academy.migration --repo-root "$PWD"
```

## Polecenia operatora

Pakiet instaluje polecenia `venom-academy-remote-training`, `venom-academy-granite-experiments`, `venom-academy-functiongemma`, `venom-academy-gemma4-operator`. Uruchamiaj je ze środowiska Pythona, w którym zainstalowano moduł, i z katalogu Venoma używanego przez operatora. Opcja `--help` pokazuje składnię i wymagane ustawienia.

Przy szkoleniu na wspólnym komputerze `venom-academy-remote-training --execution local --local-root ŚCIEŻKA --local-python PYTHON collect --run-id ID --output wynik.json` zapisuje lokalny manifest wyniku w JSON. Do `inspect-result` i `import-result` przekaż ten manifest jako `--bundle` oraz istniejący pakiet wejściowy jako `--input-bundle`. Użyj tego samego katalogu hosta. Po weryfikacji GPU `import-result --verify-local --academy-models ŚCIEŻKA` publikuje w katalogu Venoma odwołanie do adaptera w oryginalnej próbie szkoleniowej. Zachowaj katalog tej próby podczas używania wpisu. Transfer wyników między hostami SSH korzysta z pakietów ZIP i katalogu kwarantanny. Lokalne wznowienie przez `resume --run-id ID --checkpoint ŚCIEŻKA` korzysta z oryginalnego checkpointu tej próby. Opcja Gemma `prepare-session --continue-from` wymaga jawnego `--execution remote` do przygotowania transferu na inny host.

## Kontrolery uruchamiane poza API

Szablony jednostek znajdują się w [scripts/systemd](scripts/systemd). W trakcie przełączenia Venoma zmień lokalne jednostki dopiero po zainstalowaniu i sprawdzeniu tego samego wydania modułu. Zachowaj katalog roboczy Venoma, ścieżki stanu, argumenty uruchomienia i środowisko.

| Jednostka Venoma | Nowy moduł dla `python -m` |
| --- | --- |
| `venom-gemma-vast{,-guard}@.service` | `venom_module_academy.training.scripts.academy.gemma_vast_campaign` |
| `venom-remote-text.service` | `venom_module_academy.services.training_experiments.remote_text_supervisor` |
| `venom-remote-text-final.service` | `venom_module_academy.services.training_experiments.remote_text_qualification` |

Pracownicy SSH przywiązani do wcześniejszego wydania zachowują poprzednie protokoły i ścieżki wejściowe. Zmiany przypiętych zależności wykonaj po kwalifikacji wznowienia na statusie lustrzanej kampanii.

[Przygotowanie świeżego hosta SSH i wznowienie szkoleń](docs/remote-training-host.md).
