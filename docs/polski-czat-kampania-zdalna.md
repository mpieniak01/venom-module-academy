# Polski czat · plan wdrożenia zdalnej kampanii Gemmy 12B

**17.12.2026 · [Roadmapa Academy i odbiór PR 3A–5](roadmap-academy.md).** Obowiązuje jedna tymczasowa VM na kampanię. Wykonanie sprawdzono na zaślepkach. Wniosek jakościowy o bazie NF4 pozostaje otwarty.

## PR 5 · Jedno zlecenie przygotowania DEV96

**Plan implementacji z 17.12.2026.** Jedno zlecenie Academy ma odtworzyć kwalifikację, wykonać dostępne naprawy, przygotować kampanię i zwrócić jedną decyzję. Poniższe prace mają wspólny odbiór. Nie wymagają osobnych poleceń operatora. Domyślne wykonanie jest lokalne, bez sieci. Testy całego przebiegu korzystają wyłącznie z zaślepek.

### Obsługa wdrożenia lokalnego

Z katalogu Venoma z załadowanym modułem uruchom jedno zlecenie offline.

```bash
ENV_FILE=/dev/null PYTHONPATH="$PWD/modules/venom-module-academy:$PWD" \
  .venv/bin/python -m venom_module_academy.services.training_experiments.gemma_preparation \
  pl-odpowiedz-dev96-v7-20261216
```

Ten sam kontroler obsługuje `POST /api/v1/academy/experiments/campaigns/remote/text/{campaign_id}/prepare?action=run`. Akcje `status`, `pause` i `resume` są też dostępne przez `--action`. Pauza obowiązuje na granicy etapów i przed kolejnym żądaniem. Po restarcie powtórzenie zlecenia uzgadnia rejestr opłat i wykorzystuje zapis kwalifikacji zgodny z rewizją oraz skrótem raportu. Wywołanie jest synchroniczne. Wznowienie wymaga ponownego wywołania przez klienta lub operatora.

- Źródłem jest katalog `data/training/gemma-remote/<id>`. Dla v7 wystarcza istniejący wynik kwalifikacji i archiwa rozpoznane po skrótach paneli. Dla nowego układu `preparation.json` zawiera np. `{"panels":["one","two"],"limit_usd":"0.12"}`. Katalogi `panels/<nazwa>/` dostarczają panel, intencję, klucz, pakiet ocen i wzorzec w plikach JSON. Pokwitowania pochodzą z `qualification/cache`.
- Opcjonalny `offer.json` zawiera `campaign_sha256`, `proposed_vast` oraz `expires_at` ze strefą czasową. Historyczne pliki `prelaunch-*.json` służą wyłącznie do oszacowania kosztu. Domyślne limity przy pustym ENV_FILE opisują profil offline.
- Raport `.preparation/<id>/status.json` zawiera etapy, blokady, koszt, brakujące żądania i decyzję. `no_go` kończy przebieg z blokadą. Przy `decision_required` sprawdź stan obciążeń. Tylko CLI z jawnym `--approve-review-sha256` dla aktualnego skrótu partii może zlecić wycenione oceny. Niepewnego obciążenia nie ponawiaj. Po rozliczeniu kontroler ponownie oblicza wynik i koszt.
- `ready_for_approval` wskazuje nowy katalog `dev96-…` i skrót planu. Oryginał pozostaje bez zmian. Najem wymaga oddzielnego startu z tym skrótem, aktualną ofertą i nadzorem. Żaden test nie wymaga zewnętrznych usług.

### Automatyczne odświeżanie planu Vast po kwalifikacji

Dla istniejącego zlecenia użyj tego samego CLI z `--action resume --refresh-vast` w profilu Academy z dostępem do rynku Vast. Domyślne wykonanie i API nadal pracują offline. Flaga odczytuje szablon, dostępne saldo i oferty. Nie tworzy instancji ani nie ponawia ocen. Dla każdej oferty kontroler wylicza najdłuższe okno mieszczące się w limicie po odjęciu obu pul recenzji i transferu. Okno można skrócić tylko o czas odzyskany dzięki szybszemu pobraniu wag. Kontroler podnosi wtedy wymaganą przepustowość w profilu i ponownie sprawdza zapas czasu. Uwzględnia wcześniejsze wyniki hosta, jeśli są dostępne.

W katalogu zlecenia `offer.json` zawiera aktualną wycenę, `plan.json` ostatni przygotowany plan, a `status.json` wiążącą decyzję i skrót. Sprawdź zgodność skrótu i termin ważności przed zatwierdzeniem. Wycena jest ważna przez 10 minut od obserwacji. Odświeżenie po wygaśnięciu daje nowy skrót do zatwierdzenia. Wybór hosta powtarza się przy uruchomieniu w granicach zatwierdzonego profilu i ceny.

`ready_for_approval` dotyczy propozycji. Pole `start_blockers` wskazuje niespełnione limity procesu wykonawczego. Kontroler przed przyjęciem planu do kolejki sprawdza limit wiadomości, rozmowy i dnia. Przed najmem wykonawca sprawdza pozostały budżet klucza po odjęciu zużycia dziennego i nierozliczonych rezerwacji. Zatwierdzenie samej kwalifikacji nie zmienia konfiguracji usługi.

### Stan wyjściowy przed PR 5

- Wyniki są w archiwum, a przygotowanie argumentów `--archive`, porównanie pokwitowań i symulacja pułapu wymagają oddzielnych operacji. Stary raport gotowości v7 widzi tylko jeden aktualny panel.
- W v7 `automatic_start` i `independent_review_ready` są wyłączone. Brakuje `process_archives`, więc po przejściu wcześniejszych blokad `remote_gemma._pins` wybiera ścieżkę z nieistniejącym `qualification.json`. Samo uzyskanie dwóch wyników 72/72 nie przygotuje kampanii.
- Kontroler wymaga dostawcy na etapie `tick`. Przygotowanie musi działać przed wyborem wykonawcy i bez dostępu do kluczy. Brak zgody na najem nie może zatrzymywać analizy lokalnej.

### Zakres jednego wdrożenia

| Część | Zmiana w Academy | Wynik automatyczny |
| --- | --- | --- |
| 5A | W API i CLI kampanii dodać wspólne zlecenie przygotowania przed `remote_gemma.plan`. Zapisać identyfikator, rewizję wejść, tryb, limity i stan etapów przed pierwszą operacją. | Po restarcie kontroler odnajduje zlecenie. Wykonuje wszystkie niezależne prace, nawet gdy część zależna czeka na dowód. |
| 5B | W `gemma_process_qualification` odkryć oba panele z manifestu, sprawdzić skróty, rubrykę, modele, trasy i rozłączność rodzin. Uzgodnić archiwa z rejestrem opłat. | Każde pokwitowanie ma status i powód. Kopie liczą się raz, konflikt treści blokuje użycie. Wadliwa odpowiedź nadal wchodzi do kosztu. |
| 5C | W `gemma_remote_review` uruchomić walidację kompletności, wariantu, numeru tury i dosłowności cytatu przed użyciem wyniku. | Dla pustej odpowiedzi lub błędnej numeracji powstaje plan naprawy wyłącznie brakującej oceny. Zachować oryginalny numer nawet przy jednej turze. Nie przepisywać pokwitowań. |
| 5D | W `gemma_dispute_evidence` sprawdzić wymagania z całej historii, uwzględniając korekty. Rozróżniać zapowiedź od wykonania oraz obowiązek zapisu daty od konkretnej daty. | Ten sam mechanizm bada spór i błędną zgodę. Rozstrzyga tylko przy wystarczających dowodach. Bez identyfikatorów przypadków, list wyjątków i dostępu do wzorca podczas decyzji. |
| 5E | Połączyć wybór tur, arbitraż, punktację kompetencji i wpływ blokad z `gemma_pair_review` i `gemma_process_qualification`. Dla braków policzyć osiągalność obu progów przy dopuszczalnych werdyktach i sprawdzić wspólny scenariusz na zaślepkach. | Raport oddziela wynik potwierdzony, pułap i minimalny zakres uzupełnień. Gdy choć jeden panel nie może przejść, koszt zleconych uzupełnień wynosi zero. Wzorzec służy wyłącznie do pomiaru po decyzji. |
| 5F | Wykorzystać istniejącą kolejkę równoległą, rezerwacje i pamięć wyników. Najpierw uzgodnić Lunę, potem dopuścić wymagane oceny Mini po sprawdzeniu osiągalności. Po każdej partii przeliczyć braki i budżet. | W trybie offline powstaje wycena. Rzeczywiste uzupełnienie wymaga ważnej zgody na ten zakres. Dopuścić najwyżej jedną powiązaną naprawę potwierdzonego wadliwego wyniku w limicie. Niepewne obciążenie wymaga uzgodnienia, bez ponownej wysyłki. |
| 5G | Zbudować nową rewizję pakietu bez zmiany v7. Dla każdego panelu umieścić pakiet, rubrykę i obie recenzje pod katalogiem kampanii. Wygenerować względne ścieżki `process_archives` i zweryfikować `campaign_proof`, `_pins` oraz `verify_campaign`. | Gotowość recenzji wynika z kompletnych dowodów. Brak pliku lub zmiana skrótu daje konkretną blokadę. Wynik symulacji nie odblokowuje rzeczywistej kampanii. |
| 5H | Sprawdzić wersje pracownika i generatora, parę kontrola–kandydat, koszty recenzji, czas pracy modelu, transfer i rezerwę na odbiór. Wykorzystać istniejący wybór lokalnie lub Vast oraz `gemma_accounting`. | Jeden raport podaje koszt poniesiony, zarezerwowany i prognozowany, czas etapów, ważność oferty, limity dostawcy i wszystkie blokady. Nieaktualna oferta pozostaje szacunkiem. |

### Decyzja i odbiór

Kontroler zapisuje przy każdym przejściu etap, czas ostatniego postępu, przyczynę, dowód, podjętą naprawę i następne działanie. Wznawia tylko prace zależne od zmienionych danych. Operator widzi jeden raport i może wstrzymać lub wznowić zlecenie. Koniec przebiegu ma jeden z trzech wyników.

- **NO-GO** gdy próg jest nieosiągalny, ryzyko nierozstrzygnięte albo plan przekracza limity. Raport grupuje przyczyny według kompetencji i wskazuje wpływ na decyzję.
- **Potrzebna decyzja** gdy wyczerpano czynności lokalne i potrzebna jest zgoda na konkretny koszt lub rozstrzygnięcie niepewnego obciążenia. Zgoda na ocenę nie obejmuje najmu.
- **Plan do zatwierdzenia** gdy oba panele mają potwierdzone po 72/72 i kontrole przygotowania przeszły. Przed startem ponownie sprawdzić ważność parametrów i zgodę dla tej rewizji. Nie włączać automatycznego startu przy tworzeniu pakietu.

**Odbiór jednym poleceniem testowym** obejmuje wszystkie poniższe scenariusze bez ręcznego kopiowania plików, zmiany flag i wydawania poleceń pomiędzy etapami.

1. Odtworzyć punkt odniesienia v7 w dotychczasowej polityce na zaślepkach. Porównać nową politykę na tych samych wejściach. Oddzielić odzyskane dowody od braków. Powtórzenie bez zmian daje tę samą decyzję i zero nowych wywołań recenzentów.
2. Na rozłącznych rodzinach sprawdzić obie klasy sporów, błędne wspólne werdykty i kontrprzykłady ze zmianą statusu, terminu, ilości, materiału lub pominięciem obowiązku zapisu. Raportować błędne akceptacje, odrzucenia i nierozstrzygnięte tury oddzielnie. Wymagać braku błędnych rozstrzygnięć w zestawie odbiorowym.
3. Zasymulować restart po rezerwacji i po zapisie odpowiedzi, duplikat, uszkodzony skrót, brak pliku, wyczerpany limit i niepewną opłatę. Sprawdzić brak podwójnych obciążeń, brak pętli ponowień i ukończenie niezależnych kontroli.
4. Przepuścić syntetyczne 72/72 na obu panelach przez rzeczywisty kod kontrolera z atrapami usług. Sprawdzić blokadę bez zgody oraz ścieżkę po symulowanym zatwierdzeniu. Jeden najem i jedno pobranie wag, pomiar NF4, przy braku luki zakończenie, przy luce oba ramiona, zweryfikowany odbiór, zwolnienie VM, ocena poza VM i raport. Sprawdzić też wstrzymanie usuwania przy niepełnym odbiorze.

PR można odebrać z prawidłowym NO-GO na archiwum. Warunkiem jest samodzielna obsługa obu gałęzi przez kontroler. Nie obniżać progu kwalifikacji. W tym etapie nie uruchamiać usług płatnych, treningu ani FINAL48.

## Aktualny przebieg kampanii

1. **3A–3C.** Oddzielić testy od płatnych usług. Przed najmem zatwierdzić jeden plan z limitem czasu, transferu i kosztu, paczką startową, pomiarem i dwiema paczkami treningowymi. Uzbroić lokalny timer. Zapisać jeden przydział w `vast/control/assignment.json`. Katalog kontroli przechowuje przydział całej kampanii.
2. **3D–3E.** Rejestrować etapy, postęp i interwencje. Sprawdzić zależności i sandbox przed pobraniem wag. Jedna kopia służy bazie, kontroli i kandydatowi. Wznowienie wykorzystuje pliki na tej samej VM i wspólny termin. Po awarii odzyskiwać wynik lub naprawić rozpoznany problem w dozwolonym oknie.
3. **3F i 4A.** W kampanii kompetencyjnej uruchomić przypięty pomiar NF4 dla wybranej luki, również gdy wcześniejsze dowody posłużyły do przygotowania danych. Tylko kompletny pomiar z potwierdzoną luką dopuszcza trening. Prowadzić ramiona kolejno, ze wspólnym rodzicem i odrębnymi dowodami. Sprawdzać archiwa i odpowiedzi poza VM.
4. **3G.** Przed usunięciem VM potwierdzić zakończenie rozpoczętych treningów i sprawdzić lokalne kopie wyników. STOP, błąd lub utrata SSH nie omijają kontroli. Przy braku potwierdzenia wstrzymać usuwanie i zgłosić ryzyko kosztu. Wyjątek wymaga udokumentowanej awarii bez możliwości sterowania i naprawy oraz decyzji operatora. Po zamknięciu przeprowadzić wymagane recenzje z zebranych wyników. Raport ma rozdzielać stan zasobów, koszt, transfer, jakość i decyzję. Nowy najem wymaga nowej kampanii. Testy automatyczne nie korzystają z płatnych usług.

## Co ma zrobić Academy

Operator wybiera kompetencję, dopuszczone dane, rodzica, limit czasu, kosztu i prób. Academy przedstawia plan i po zatwierdzeniu prowadzi kampanię poza sesją rozmowy. GPU zdalnego hosta wykonuje trening i generację. Kontroler zleca ocenę pełnych rozmów przez OpenRouter, pilnuje budżetu, odzyskuje wyniki i zamyka zasoby. Raport odpowiada na dwa pytania. Czy proces ukończył się bez interwencji? Czy konkretny adapter poprawił polski czat?

Pierwszy cel jakościowy to gotowa odpowiedź po korekcie z zachowaniem wcześniejszych ustaleń. Mierzymy wszystkie tury i pełne rozmowy w czterech grupach. Ocena pozostaje automatyczna, a materiał dobieramy pod klasę błędów.

Academy zachowuje jawnie wybierany trening lokalny i lokalne wznowienia. Na zewnętrzny host kierujemy kampanię, gdy większość płatnego okna jest dostępna na pracę modelu zgodnie z [warunkiem przejścia na wykonanie zdalne](roadmap-academy.md#kiedy-szkolić-zdalnie). Przygotowanie danych i weryfikację artefaktów wykonujemy przed najmem, a recenzje po zwolnieniu VM. Brak danych, oceny lub hosta kończy etap jawnym powodem. Lokalna generacja i trening wymagają jawnego wyboru operatora.

## Stan integracji przed PR 2A

| Element | Co działa w repozytorium | Co trzeba połączyć |
| --- | --- | --- |
| [API](../venom_module_academy/api/routes/academy_experiment_campaigns.py) i [kontroler](../venom_module_academy/services/training_experiments/remote_text.py) | Plan, start po skrócie, status, stop, pobranie dowodów i cykliczne przetwarzanie. | Obsługa dowodów i kwalifikacja korzystają z kodu Omni. Dodać obsługę Gemmy pod tym samym API i w tej samej kolejce. |
| [Program Gemmy](../venom_module_academy/training/scripts/academy/gemma_program.py) | Wybór celu, kontrola danych i powiązanie ramienia z parą. | Zbudować jedno nadrzędne zlecenie dla dwóch przebiegów, z jednym budżetem i jednym wynikiem. |
| [Wykonawca](../venom_module_academy/training/scripts/academy/gemma_vast_campaign.py) | Walidacja, najem lub przejęcie hosta, trening, generacja bazy i jednego adaptera, odbiór, zwolnienie, recenzja. | Oddzielić odbiór jednego przebiegu od recenzji pary. Dwa porównania z bazą nie dowodzą przewagi danych kandydata nad kontrolą. |
| [Decyzja](../venom_module_academy/training/scripts/academy/gemma_campaign_decision.py) | Weryfikacja kwalifikacji, regresji, przyrostu i niezależnej recenzji. Najlepszy wynik etapu to `confirmation_required`. | Automatycznie zamówić i powiązać drugą ocenę. Kontroler musi obsłużyć potwierdzenie, limit prób i zakończenie. |

Kampania historyczna `pl-korekta-20261214` ma `baseline_training_gate_met=false`, `automatic_start=false`, oczekujący host i wygasłe plany ofert. Wcześniejsza próba bazy nie odtworzyła wskazanej luki. Zachować te dowody. Do nowej kampanii dobrać cel na podstawie powtarzalnej luki modelu i wystawić nowy plan. Wyniki v10 dotyczą redakcji odpowiedzi. Odtworzenie ręcznych ocen potwierdziło mechanizm wznowienia. Oba źródła mają zastosowanie regresyjne.

## PR 2A · jedno zlecenie od API do raportu bez kosztów

To pierwszy odbiór integracji. Przeprowadzić go przez zwykłe API i działający mechanizm kolejki z podstawionymi klientami dostawców w testach. Wykorzystać rzeczywiste funkcje walidacji, porównania i decyzji. Bez nowych skryptów kampanii w katalogu danych.

1. W `services/training_experiments/remote_text.py` rozszerzyć kontrakt planu o jawny profil programu Gemmy. Zachować odczyt starych zleceń i ich skróty. Wychodzić od istniejących metod plan, start, tick, status i stop. Powtórny start z tym samym skrótem ma zwrócić istniejący przebieg. Zmiana zatwierdzonego planu wymaga nowej wersji.
2. W module Academy wyodrębnić obsługę Gemmy za interfejsem wykonawcy. Kontroler jest jedynym właścicielem decyzji o uruchomieniu. Istniejące usługi Gemmy obsługują wykonanie i nadzór przydzielonego zadania. Zachować ścieżkę CLI dla dotychczasowych pojedynczych zleceń.
3. Zapisać trwałe powiązanie identyfikatora kampanii, skrótu planu, pary, rodzica, wersji danych i kodu, rubryki, kwalifikacji, panelu, parametrów generacji i limitów. Każde ramię ma własny identyfikator przebiegu, próby, zasobu i archiwum. Zapisać zamiar przed operacją płatną i pokwitowanie po niej. Po restarcie uzgodnić stan z dostawcą przed ponowieniem. Niejednoznaczność zatrzymuje nowy wydatek.
4. Przeprowadzić kolejkę przez przygotowanie, sprawdzenie uprawnień, wykonanie ramion, odbiór dowodów, zwolnienie, recenzję, decyzję i raport. Stan zasobów i księgowania prowadzić osobno od jakości. Równoległe wywołania tick muszą używać istniejącej blokady. Stop blokuje nowe próby i pozostawia czynny odbiór oraz sprzątanie.
5. Udostępnić w statusie przyczynę blokady, następny krok, termin, sumę kosztów, identyfikatory dowodów oraz wynik. Historyczny plan ma zwrócić blokady przed jakąkolwiek operacją płatną. Dodatkowy poprawny zestaw testowy ma dojść aż do rzeczywistej decyzji.

**Odbiór PR 2A.** Test integracyjny wywołuje plan i start, przerywa kontroler po pierwszym ramieniu, odtwarza go z dysku i kończy status oraz pobranie raportu. Sprawdza pojedyncze wykonanie każdego ramienia, brak powtórnego opłacenia ocen, zgodność skrótów z przebiegiem ciągłym, zero ręcznych ocen i zero połączeń z usługami zewnętrznymi. Osobny test odrzuca zły skrót, brak kwalifikacji i niedozwolony start. Zachować testy istniejących kampanii Omni.

### Odbiór offline PR 2A · 15.12.2026

[Kontroler Gemmy](../venom_module_academy/services/training_experiments/remote_gemma.py) korzysta z istniejącej kolejki i blokad. [Testy odbioru](../tests/relocated_model_operators/test_gemma_pair_controller.py) podstawiają wykonawcę i pokwitowania recenzenta, blokują połączenia i wykorzystują właściwe funkcje kontroli kwalifikacji, generacji, porównania oraz decyzji. Zestaw 266 testów obejmuje też kontrakt API, kampanie Omni i odzyskiwanie przebiegów. Test ze stałym losowaniem zaślepienia potwierdził identyczność skrótu raportu po restarcie i utracie odpowiedzi recenzenta. Oddzielna próba w dwóch procesach Pythona potwierdziła wznowienie od kandydata. Oczekiwany wynik syntetyczny to regresja po utracie rozmowy B. Nie jest to pomiar jakości Gemmy.

**Kontrakt operatora.** W katalogu `ACADEMY_TRAINING_DIR/gemma-remote/<campaign_id>/` znajdują się `campaign.json`, `pair.json` z programu Gemmy, `dev.json`, `rubric.md` oraz `qualification.json` z rejestracji recenzenta. Pierwsza wersja obsługuje wspólnego rodzica bazowego i jedną próbę na ramię. Manifest kampanii podaje `id`, `baseline_training_gate_met`, `automatic_start`, `generation_profile_sha256` i `code_sha256`. Plan historyczny zwraca blokady bez otwierania plików paneli. Zmiana zatwierdzonego planu wymaga nowego identyfikatora.

W API pod `/api/v1/academy/experiments/campaigns/remote/text` wywołanie `POST /plan` przyjmuje np.

```json
{"program":"gemma_pair_v1","campaign_id":"pilot","max_seconds":60,"max_cost_microusd":50}
```

Po sprawdzeniu blokad i nadzorcy `POST /pilot/start` przyjmuje `plan_sha256`. Postęp pokazuje `GET /pilot`. Zatrzymanie przez `POST /pilot/stop` pozostawia aktywny odbiór i zwolnienie. Po zakończeniu `GET /pilot/evidence/report` zwraca JSON sprawdzony względem `report_sha256`. Przy nieznanym wyniku operacji kontroler wyłącznie uzgadnia pokwitowanie, bez ponowienia wydatku. Kwoty w testach są symulowane.

**Stan po PR 2A.** Wykonawcę przekazuje się jako `RemoteTextService(..., gemma=...)`. Domyślna fabryka nie udostępnia płatnego wykonawcy Gemmy. Bez niego start jest zablokowany. Zdalny pilot i niezależna druga opinia pozostają do odbioru. Decyzja PR 2A dotyczy kandydata względem rodzica. Pełne porównanie względem treningu kontrolnego należy do PR 1B.

## PR 1B · automatyczna ocena pary

- Zgrupować zgodne generacje rodzica, adaptera kontrolnego i adaptera kandydata. Wymagać wspólnego panelu, szablonu, limitu kontekstu, parametrów generacji i redakcji. Związać każdą odpowiedź z wagami i rodziną. Zbieżną generację bazy rozliczyć raz. Przy rozbieżności tożsamości wstrzymać porównanie.
- Wykorzystać `gemma_conversation_compare.py`, `gemma_remote_review.py` i `gemma_review_qualification.py`. Przygotować jeden zaślepiony pakiet. Automatycznie zbudować dwa porównania z tych samych ocen. Kandydat musi poprawić wynik względem kontrolnego treningu i zachować zaliczenia rodzica. Raport pokazuje oba bilanse rodzin. Sprawdzić wymagania funkcji przyjmujących wyłącznie bazę i jeden adapter.
- Sprawdzić przypiętą kwalifikację dla faktycznej rubryki i tożsamości recenzenta. Zachować cache zgodnych pokwitowań oraz rozliczenie nowych wywołań. Drugi niezależny recenzent dostaje tę samą próbkę rodzin dla wszystkich ramion, obejmującą rodziny zmieniające decyzję i wcześniej ustaloną próbkę kontrolną. Zweryfikować jego tożsamość i koszt. Niezgodność wpływająca na decyzję daje `unresolved`. Ucięcie generacji obciąża model. Utrata transmisji jest brakiem dowodu.
- Zachować reguły `decide` dla porównania z rodzicem. Nowy błąd krytyczny lub utracona rozmowa daje regresję. Pozostałe krytyczne lub przyrost poniżej dwóch niezależnych rodzin nie pozwalają potwierdzać poprawy. Przed startem przypiąć dodatkowy próg względem treningu kontrolnego. Dla pierwszej wersji proponujemy również co najmniej dwie odzyskane rodziny i zero strat względem kontroli.

**Odbiór.** Testy obejmują regresję, brak poprawy, brak drugiej opinii, spór, fałszywy skrót, poprawę tylko względem bazy oraz zgodną decyzję o potwierdzeniu. Po utracie procesu między recenzjami wraca jedynie brakująca ocena. Przed pilotem przeprowadzić przez tę ścieżkę automatycznie pozyskane pokwitowania przy zgodnej kwalifikacji i przyznanym limicie usługi.

### Odbiór offline PR 1B · 15.12.2026

W `campaign.json` operator podaje także `independent_reviewer` z polami `model`, `provider`, `route` oraz `audit_families` z co najmniej jedną rodziną panelu DEV. Plan wiąże te wartości ze skrótami recenzentów, rubryką i progiem dwóch rodzin przy zerze strat. Główny recenzent wymaga zgodnej kwalifikacji. Druga opinia wymaga innego modelu. Sama weryfikacja tożsamości drugiego modelu nie mierzy jego trafności.

Po zebraniu trzech generacji kontroler uruchamia `review → independent → decide → report`. Recenzenci otrzymują zaślepione rozmowy. Drugi ocenia wszystkie warianty w pełnych rodzinach wybranych do audytu, z różnicą zaliczeń, błędem krytycznym lub niepewną oceną. Raport zawiera bilans wobec bazy w `result.quality`, wobec kontroli w `result.control_quality`, faktyczną próbkę w `result.audit_families` i koszt każdego recenzenta w `result.review_costs_usd`.

Tylko zgodna poprawa względem obu odniesień pozwala przejść do potwierdzenia (`confirmation_required`). Pozostałe decyzje zachowują rodzica. Żaden wynik nie zezwala na aktywację. Po utracie odpowiedzi kontroler odczytuje pokwitowanie, bez ponowienia zlecenia. Jeśli nie odzyska kompletnego dowodu, raport wskazuje `unresolved` i `billing=pending`. Suma obejmuje wtedy wyłącznie rozliczone operacje. Przed kolejnym zleceniem trzeba uzgodnić otwartą operację z rejestrem usługi.

Testy wykorzystują symulowane generacje i transport HTTP, rzeczywisty kod rejestru kosztów, ocen, weryfikacji pokwitowań oraz wznowienia. Przed pilotem pozostaje sprawdzenie obu recenzji z rzeczywistymi pokwitowaniami w przyznanym limicie usługi. Domyślna fabryka nadal blokuje płatny start Gemmy.

## Historia PR 2B · wykonanie na zdalnym hoście

Poniższy zapis dokumentuje poprzednią implementację. Procedurę operacyjną zastępuje [PR 3A–3G](roadmap-academy.md).

1. Wykorzystać wycenę Vast, przygotowanie hosta, sprawdzenie sandboxa i przypiętą rewizję modułu. Zarezerwować czas i koszt transferu, recenzji oraz zamknięcia. Sprawdzić całkowity limit przed każdym wydatkiem. Przeterminowana oferta wymaga odświeżenia w granicach zatwierdzonej polityki. Klucze usług pozostają na kontrolerze.
2. Uruchamiać ramiona kolejno, ze wspólnym rodzicem i porównywalną dawką uczenia. Zweryfikować checkpointy, generacje i archiwa poza VM przed jej zwolnieniem. Każdy etap ma termin i osobny zapis stanu. Po błędzie odebrać dostępne wyniki w rezerwie czasu i zamknąć zasoby.
3. Sprawdzić przed najmem tryb przedpłaty bez automatycznego doładowania. W kampanii z 15.12 operator wybrał Academy i Vast bez dodatkowego hosta. Timer systemd w WSL działa niezależnie od procesu kontrolera i wymaga działającego WSL z dostępem do sieci. Po zakończeniu uzgodnić VM, wolumeny i koszty.

**Odbiór pilota po zatwierdzeniu wydatku.** Jedno zlecenie na dopuszczonym pakiecie, kontrolowane przerwanie, wznowienie na przypisanym zasobie, dowody poza VM, brak duplikatów, automatyczna ocena, raport oraz potwierdzony brak pozostawionych zasobów kampanii. Wynik symulacji CPU nie zamyka tego odbioru.

### Wykonawca PR 2B · 15.12.2026

Kontroler zapisuje przydział w `vast/<ramię>/assignment.json` przed utworzeniem VM. Po utracie odpowiedzi odczytuje dziennik tego samego planu. Przy pierwszym ramieniu zbiera bazę i kontrolę, przy drugim tylko kandydata. Sprawdza archiwum, tożsamość adaptera i generacje przed przejściem do następnego ramienia. Po błędzie lub cofnięciu zgody pozostają do wykonania uzgodnienie przydziału, odbiór dostępnych wyników i zamknięcie. Niepotwierdzone zamknięcie wstrzymuje dalsze kroki.

**Warunki uruchomienia**

- W katalogu wejściowym umieścić także `control.zip`, `candidate.zip` i `weights.json`. W obiekcie `vast` w `campaign.json` podać skróty SHA-256 w `bundles.control`, `bundles.candidate` i `weights_sha256`, pełny `commit` wydania Academy oraz `system`, `context`, `max_new_tokens`, `seed`.
- `profile` musi spełniać schemat `WorkloadProfile`, z przypiętą konfiguracją szablonu, czasem pracy i transferem w obu kierunkach. `seconds` i `max_cost_microusd` dotyczą jednego ramienia. Czas obejmuje `collection_reserve_seconds` oraz 180 s na zamknięcie. Podać też `max_hourly_microusd`. `review_seconds` i `review_microusd` dotyczą każdej z dwóch recenzji. Oferta po wygaśnięciu wymaga ponownej wyceny w tych samych granicach.
- Operator konfiguruje `ACADEMY_GEMMA_SSH_CONFIG` i `ACADEMY_GEMMA_GUARD` na kontrolerze. Dopiero po zatwierdzeniu wydatku przypisuje dokładny skrót planu do `ACADEMY_GEMMA_APPROVED_PLAN`. Zmiana planu wymaga nowej zgody. Po wycofaniu zgody ponownie uruchomić kontroler z zachowanym dziennikiem i dostępem do sprzątania.

**Opcjonalny adapter zewnętrzny**

`ACADEMY_GEMMA_GUARD` wskazuje bezwzględną ścieżkę zaufanego programu operatora. Program odbiera JSON na stdin z polami `action`, `assignment` i jednorazowym `nonce`. Odpowiada na stdout obiektem JSON z `independent=true`, `confirmed=true` i `request_sha256` obliczonym przez `retention.fingerprint` dla całego żądania. Limit odpowiedzi wynosi 20 s. Adapter dostaje tylko PATH w środowisku. Skrót wiąże odpowiedź z żądaniem. Za rzeczywiste wykonanie nadzoru odpowiada niezależna usługa.

1. `check` potwierdza dostępność usługi dla skrótu planu i rewizji.
2. `arm` przed utworzeniem VM trwale rejestruje operację, powiązanie kampanii i planu Vast, skrót najmu, host, maszynę, limit i `deadline_unix`. Nadzorca musi samodzielnie odnaleźć i zamknąć przypisane zasoby po terminie również przy utracie całego kontrolera.
3. `prepare` dla przypisanego `instance_id` potwierdza gotowy szablon i przypięty klucz SSH, zwraca `host` z polami `repo`, `root`, `python`, `sandbox_manifest`, `known_hosts_sha256`. Academy dodatkowo sprawdza dziennik, zaufanie SSH, rewizję i sandbox.
4. `close` obsługuje także VM, która nie osiągnęła gotowości. Musi być bezpieczne przy powtórzeniu. Academy weryfikuje zniknięcie zasobów u dostawcy.

Raport rozróżnia rezerwę `reserved_microusd` i sumę znanych opłat `cost_microusd`. Kontroler ponownie odczytuje opóźniony rachunek przed raportem. `provisional` oznacza naliczenia wstępne, a `pending` wymaga dalszego uzgodnienia. Dla zamkniętego ramienia z potwierdzoną własnością można odświeżyć `billing.json` przez `gemma_vast_campaign --refresh-billing` bez ponownego najmu. Raport zachowuje stan z chwili wystawienia.

**Pozostały odbiór** obejmuje wykonanie na przypiętej rewizji, potwierdzenie rozliczeń i weryfikację recenzji w pilocie po wykazaniu luki. Testy offline podstawiają dostawcę, nadzorcę, host i usługi ocen.

### Pomiar NF4 przed treningiem

Moduł `gemma_vast_baseline` przygotowuje żądanie `base_only` dla zakwalifikowanej VM. Ten tryb nie przyjmuje adaptera ani identyfikatora próby treningowej. Na GPU trafiają pytania DEV, ustawienia generacji i manifest wag. Oczekiwane odpowiedzi i klucz OpenRouter pozostają na kontrolerze. Model wykonuje obliczenia NF4 na GPU Vast. Recenzenci przez OpenRouter oceniają późniejsze zaślepione porównania. Klucz usługi nie jest potrzebny do samego treningu ani do deterministycznej oceny tego pomiaru.

Próba redakcji obejmuje osiem rodzin po trzy tury. Każde polecenie wymaga dokładnego tekstu po wskazanych zmianach. Kontroler porównuje wynik po normalizacji Unicode NFC i usunięciu skrajnych białych znaków. Dwie różne rodziny z błędną odpowiedzią końcową potwierdzają lukę w tym zadaniu. Brak lub ucięcie odpowiedzi blokuje rozstrzygnięcie. Wynik sam nie uprawnia do treningu.

Pomiar jest funkcją odbioru z już przypisanej VM. Przydział, nadzór i zwolnienie obsługuje gemma_vast_probe.run. Koszt pomiaru wchodzi do łącznych 2 USD na Vast. Pułap recenzji wynosi 0,025 USD na recenzenta, łącznie 0,05 USD.

## Po PR 3G · program poprawy polskiego czatu i panel Academy

Dla polszczyzny obowiązuje [plan diagnozy i celowanego doszkolenia](kompetencje-jezykowe-pl.md). Rozbieżność finału z wzorcem jest sygnałem do klasyfikacji. Przed wyborem zbioru treningowego trzeba odróżnić błąd językowy od zmiany osoby, błędu wejścia i dopuszczalnej parafrazy. W trybie kompetencyjnym PR 4A klasyfikuje zapisane tury, 4B przygotowuje parę przed najmem, a 4C ocenia efekt i koszt.

- Wybrać cel na podstawie zbiorczych wyników rozmów. Weryfikować, czy wejście modelu zawierało poprawne dane. Problemy routingu, brak źródła lub wykonania narzędzia kierować do odpowiedniej warstwy aplikacji. Jeśli dla celu brakuje dowodu luki, użyć pasujących generacji rodzica albo zaplanować zdalny pomiar bazy w budżecie. Bez potwierdzonej luki zakończyć hipotezę i zapisać powód.
- Przygotować parę danych ze źródeł dopuszczonych do szkolenia. Sprawdzić bliskie warianty i rozłączność rodzin treningu, DEV, potwierdzenia oraz rezerwy końcowej na podstawie manifestów. Chronić treść rezerwy przed treningiem i doborem prób. Przypiąć kolejność wariantów, limit i kryterium kontynuacji. Kolejny wariant może ruszyć tylko według tej polityki.
- DEV96 wymaga co najmniej 72/96 rozmów, 16/24 w każdej grupie, zera krytycznych, zachowania zaliczeń rodzica i przyrostu zgodnego z polityką. Potwierdzić efekt na osobnych rodzinach i innym ziarnie. Po spełnieniu bramek i uzyskaniu uprawnienia dopuścić raz jednego finalistę do FINAL48 na hoście oceny. Próg wynosi 36/48 i 8/12 w grupie, zero krytycznych i zachowane zaliczenia rodzica. Wznowienie korzysta z istniejącego pokwitowania.
- Rozszerzyć `web-next/components/academy/remote-text-campaigns.tsx` i klienta API o plan, budżet, postęp ramion, powody zatrzymania, koszt, wynik i archiwum. Raport zawiera `best_observed`, `best_qualified`, odzyskane i utracone rodziny, krytyczne, liczbę interwencji i ponownie użytych recenzji. Zachowanie rodzica jest prawidłowym zakończeniem. Nierozstrzygnięte porównanie zachowuje przyczynę i blokuje awans.
- Studio ma odrębny odbiór produktu. Wymaga 40/48 rozmów, 10/12 w każdej grupie, zera krytycznych, mediany do pierwszej treści do 500 ms, P90 do 2000 ms, dowodów narzędzi, historii po restarcie i możliwości wycofania.

**Miara zakończenia programu automatyzacji.** Po przyjęciu jednego zlecenia operator nie przenosi plików, nie wpisuje ocen i nie uruchamia kolejnych kroków. Kontroler kończy w przyznanym budżecie, także po restarcie. Raport pozwala niezależnie zweryfikować jakość, rozliczenie, stan zasobów i decyzję o zachowaniu rodzica lub skierowaniu finalisty do odbioru.

### Historia osobnego pomiaru NF4 · 15.12.2026

W kampanii `pl-redakcja-nf4-20261215` kontroler wywołuje `gemma_vast_probe.run(executor, root, digest, commit)`. Argument `root` wskazuje katalog kampanii. Skrót zamrożonego manifestu to `9bf3f7d801fb8afefa995a12987584ffba5288f3dffb754d4c4444ffdbdb227b`. Czwarta próba używa lokalnej rewizji wykonawcy `0c6284d5659ae63a2a36fea9221c5be9cca813f8`. Kontroler pozostaje w katalogu roboczym Academy.

- Profil wyjściowy obejmuje 60 minut. Kontroler skraca pomiar do 38 minut z rezerwą na zamknięcie. W czwartej próbie `prior-cost.json` rezerwuje 450 000 mikro-USD na trzy wcześniejsze najmy. Z limitu 2 USD pozostaje po 516 666 mikro-USD na pomiar i po tyle samo na każde z dwóch ewentualnych ramion pilota. Rezerwa różni się od kwoty naliczonej przez Vast. Limit recenzji wynosi po 25 000 mikro-USD.
- Pierwsze trzy najmy zakończyły się przed generacją. Przyczynami były limit pobrania małego pliku przy przekierowaniu HTTP, odrzucenie ścieżki known_hosts i konflikt dwóch instalacji środowiska. Operator ręcznie inicjował kolejne próby. W czwartej próbie działa pojedyncza instalacja zależności przez uv z weryfikacją skrótów.
- Pomiar korzysta z rejestru przydziałów w `vast/probe`. Wznowienie odczytuje ten sam plan. Po utracie odpowiedzi na utworzenie VM kontroler próbuje odnaleźć i zamknąć przypisany zasób. Dopóki brakuje potwierdzenia zamknięcia lub wiarygodnej kwoty, raport nie przydziela budżetu na pilota.
- Historyczny pomiar dosłowny, bez uprawnienia do uruchomienia pary kompetencyjnej. Warunkiem dalszej pracy były błędy dosłownej redakcji w finałach co najmniej dwóch spośród ośmiu różnych rodzin oraz brak uciętych odpowiedzi w 24 turach. Sam raport nie uruchamia treningu.
- Wykonawca korzysta z LocalGuard. Sprawdza ustawienia płatności, zakłada timer przed utworzeniem VM i kończy najem przez destroy. Przedpłata ogranicza ekspozycję do salda konta. Limit kampanii sprawdza kontroler. Klucz Vast pozostaje w Academy.

#### Wynik i zmiana obsługi awarii

Czwarta maszyna osiągnęła `host-ready`. Kwalifikacja przez SSH zwróciła `vast.text_sandbox_unqualified`. Stara wersja nie zapisała dokładniejszej przyczyny. Wszystkie cztery VM zostały usunięte. Wstępny koszt wyniósł 0,440 USD. Zebrano 0 z 24 odpowiedzi. Luka pozostaje nierozstrzygnięta. Szczegóły zawiera `data/training/gemma-remote/pl-redakcja-nf4-20261215/execution-report.json` w katalogu Venoma.

Po próbie zmieniono procedurę w Academy. Paczka z rewizją `78ed9881f64e5beaa4798360f0d0d860f7d8c748` i plikiem `SHA256SUMS` znajduje się w katalogu `adaptive-staging` obok raportu. Nie wznawiać zakończonych przydziałów. Przed pobraniem wag skrypt sprawdza zapis i odczyt w Dockerze. W razie błędu sprawdza usługę i obraz, podejmuje jedną próbę naprawy i ponawia kontrolę w świeżym kontenerze na tej samej VM. Pobieranie wag zachowuje poprawne pliki, wznawia częściowe i weryfikuje pełną sumę SHA-256. Kwalifikacja SSH może ponownie połączyć się z tym samym hostem po przekroczeniu czasu lub utracie transportu. Negatywna kwalifikacja nadal wyklucza generację. Wyniki odpowiedzi modelu pozostają niezmienione. Nowy przebieg zweryfikowano lokalnie z symulowanymi awariami.
