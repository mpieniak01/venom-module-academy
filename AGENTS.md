# Academy · instrukcja dla agenta

Obowiązują instrukcje użytkownika i bramki hosta. Ten katalog jest osobnym repozytorium. Sprawdź jego root, gałąź i stan przed edycją. Rozróżnij istniejące zmiany od własnych. Nie ruszaj Rider-Pi, innych hostów ani stosu bez związku z zadaniem.

## Decyzja o pracy

- Ustal cel użytkownika, ostatni potwierdzony wynik, limit i kryterium zakończenia. Pytanie o stan lub analizę nie uruchamia kampanii. Przy „kolejnym etapie” przeczytaj właściwy fragment [roadmapy](docs/roadmap-academy.md) i sprawdź stan w kodzie lub raporcie. Oddziel plan, implementację, odbiór offline i wynik operacyjny.
- Ograniczony czas i budżet. Używaj gotowych modeli. Wykorzystaj zapisane dowody przed nową próbą. Rozdziel błędy wejścia, modelu, obróbki i oceny. Rozbieżność tekstu ze wzorcem sama nie uzasadnia treningu.
- Przed płatną kwalifikacją recenzenta sprawdź wcześniejsze porównania w `docs_dev/_reports` hosta i zapisane kwalifikacje oraz pokwitowania kampanii. W raporcie wskaż, które wyniki zachowują ważność, oraz uzasadnij zakres brakujących dowodów zmianą rubryki, protokołu, panelu lub trasy. Odtwórz zgodne oceny z pokwitowań i ogranicz nowy pomiar do nierozstrzygniętego zakresu.
- Powtarzalne błędy polszczyzny przy poprawnym wejściu kieruj do [doszkolenia kompetencji](docs/kompetencje-jezykowe-pl.md). Sprawdzaj przeniesienie na nowe rodziny i zachowanie ról. Bez list wyjątków dla imion, poprawek zdań na wyjściu i seryjnych lokalnych DEV. Po osiągnięciu celu lub braku opłacalnego przyrostu zakończ wariant.

## Testy i wydatki

- Testy wyłącznie na zaślepkach, także awarie, restart, interwencja i sprzątanie. Bez płatnego E2E, prawdziwych kluczy, najmu, treningu i otwierania FINAL48. Z katalogu Venoma uruchamiaj testy modułu osobno, np. `ENV_FILE=/dev/null PYTHONPATH="$PWD/modules/venom-module-academy:$PWD" .venv/bin/python -m pytest -q --import-mode=importlib modules/venom-module-academy/tests/test_offline_policy.py`. Dobierz plik do zmiany. Bramka hosta nie dowodzi pokrycia modułu.
- Zachowaj lokalny trening i wznowienie jako jawny wybór operatora. Preferuj zdalne wykonanie, gdy praca modelu ma zająć ponad połowę płatnego okna. Przed najmem sprawdź narzut przygotowania i transferu oraz rezerwę na odbiór i zamknięcie zgodnie z [roadmapą](docs/roadmap-academy.md#kiedy-szkolić-zdalnie).
- Realna kampania to osobne zadanie w granicach aktualnej zgody. Jeden tymczasowy najem, jeden zestaw wag, wspólny termin. Po awarii zabezpiecz dowody, rozpoznaj przyczynę, napraw w dozwolonym zakresie na tej samej VM i wznów od potwierdzonego etapu. Nie powtarzaj niepewnego startu. Przed usunięciem VM potwierdź zakończenie rozpoczętych treningów i sprawdź lokalne kopie wyników. STOP, timeout i utrata SSH nie pozwalają ominąć tej kontroli. Przy braku dowodów wstrzymaj usuwanie i zgłoś ryzyko kosztu. Wyjątek wymaga udokumentowanej awarii bez możliwości sterowania i naprawy hosta oraz decyzji operatora. Bez automatycznego kolejnego najmu.

## Kontekst i przekazanie

- Odczytuj wskazane sekcje i agregaty. Najpierw etap, ostatni postęp, kod przyczyny i ścieżka dowodu. Po ucięciu zawęź filtr. Przy długim procesie zachowaj identyfikator, czekaj na zmianę i odbierz kod wyjścia. Nie uruchamiaj drugiej kopii. Oddziel błąd uruchomienia Windows, WSL i procesu aplikacji.
- Przy zmianie etapu zostaw krótki stan w raporcie zadania. Podaj repo i rewizję, zmiany robocze, wynik z dowodem, aktywne zasoby, koszt, ograniczenia i następny krok. Nie kopiuj pełnych logów, sekretów ani historii rozmowy. [Analiza sesji](docs/audyt-sesji-codex-20261215.md) służy do audytu, bez obowiązku czytania przy każdym zadaniu.
