# Academy · audyt sesji Codex z 14–15 grudnia 2026

## Wnioski dla kolejnego zadania

Największy koszt organizacyjny powstał w serii lokalnych iteracji i powrotów do długiego kontekstu. Skrócenie wtyczki pomaga na wejściu. O skali dalszego zużycia decydują wybór zadania, ilość wczytywanych wyników i sposób oczekiwania na pracę. Zasady wykonawcze są w [AGENTS.md](../AGENTS.md). Ostatni plan doszkalania opisuje [PR 4A–4C](kompetencje-jezykowe-pl.md). To propozycja implementacji, a skuteczność bazy NF4 pozostaje nierozstrzygnięta.

## Dane i granice pomiaru

Odczyt lokalnego dziennika głównego wątku 01a274e5 z pominięciem bieżącego audytu. Granicą jest wiadomość użytkownika z prośbą o audyt. Dla każdej fazy policzono różnicę skumulowanych liczników token_count, bez sumowania kolejnych stanów licznika. Zliczono wywołania funkcji i narzędzi niestandardowych oraz osobno wyniki z oznaczeniem ucięcia. Zakresy odpowiadają kolejności task_started. Nie doliczano osobnych dzienników workerów. Dane nie dają rozliczenia finansowego Codex ani miary zmarnowanych tokenów.

| Obserwacja | Wynik |
|---|---:|
| Tokeny wejścia ogółem | 183 726 860 |
| W tym wejście z pamięci podręcznej | 180 085 594 |
| Wejście po odjęciu pamięci podręcznej | 3 641 266 |
| Tokeny wyjściowe | 727 894 |
| Wywołania narzędzi, w tym oczekiwania | 2 392 |
| Kompresje kontekstu | 23 |
| Wyniki z komunikatem o ucięciu | 121 |

| Fragment sesji | Wywołania | Wejście poza cache | Wyjście | Kompresje |
|---|---:|---:|---:|---:|
| 4–12 · od sprawdzenia bazy do poprawki „we wtorek” | 925 | 1 270 321 | 275 398 | 6 |
| 4–23 · cała faza do przywrócenia runtime, w tym 4–12 | 1 701 | 2 494 104 | 518 883 | 15 |
| 33–35 · zabezpieczenie i próby Vast | 308 | 299 545 | 55 836 | 3 |
| 38 · integracja PR 3A–3G | 80 | 113 148 | 23 100 | 1 |

Zakresy 4–12 i 4–23 nakładają się. W fazie 4–23 były też prace porządkowe, planowanie i wymagane kontrole. Część poprawek jednostkowych została zamówiona wprost. Błędem prowadzenia projektu było utrwalanie tej metody jako sposobu wyboru kolejnych etapów. W przyszłości po realizacji konkretnej prośby agent powinien wskazać mechanizm wspólny dla całej klasy i koszt dalszej iteracji.

## Błędy, skutki i sprawdzalne korekty

| Sytuacja | Wniosek i oczekiwane zachowanie agenta |
|---|---|
| Główny cel automatyzacji ustępował lokalnym poprawkom fleksji, imion i formatów. | Dla nowego etapu sprawdzić ostatni raport i wybierać według przyrostu na niezależnych rodzinach. W jednym z porównań wołacz 5/5 współistniał ze spadkiem retencji z 12/12 do 11/12. Raportować ocenę pełnych rozmów i regresje. |
| Różnica względem oczekiwanego tekstu mogła zostać uznana za diagnozę. | Oddzielić poprawną parafrazę, błąd danych wejściowych, generację, obróbkę i ocenę. Doszkalanie wymaga powtarzalnej przyczyny. Nie dopisywać wyjątków dla kolejnych imion. |
| Rozważano Rider-Pi jako dodatkowego nadzorcę. | Użytkownik przejściowo dopuścił sprawdzenie tej opcji. Po zawężeniu zakresu obowiązują Academy i Vast. Nie przenosić nazwy wtyczki ani dawnych zgód do architektury następnego etapu. |
| Cztery najmy zakończone przed generacją. | Raport wykonania wymienia kolejno limit przekierowania curl, ścieżkę skrótu known_hosts, konflikt środowisk przygotowania i odrzucony sandbox. Ostatni szczegół przyczyny został utracony. Nie przypisywać tej awarii łączu bez dowodu. Testować te przypadki na zaślepkach, sprawdzać środowisko przed wagami i naprawiać na przypisanej VM. |
| Pomylenie rozmiaru wag, rzeczywistego ruchu i kosztu. | Rozmiar z manifestu, przyrost plików i rachunek dostawcy pokazać oddzielnie. 23,95 GB to wielkość zestawu. Oszczędność przy trzech pełnych pobraniach jest wyliczeniem hipotetycznym. |
| Wyniki offline opisywane skrótem „wykonane”. | Oddzielać zmiany w katalogu roboczym, commit, opublikowany PR, wydanie, wynik symulacji i dowód z produkcji. Zielone testy nie rozstrzygają jakości GPU ani naliczeń. |
| W 8 wynikach pojawiło się 0x80070003. W zadaniach 22–23 było 15 wyników jednocześnie zawierających kod wyjścia 1, znaki NUL i Wsl/Service/E_UNEXPECTED. | Błąd startu narzędzia Windows odróżniać od awarii usługi WSL i błędu aplikacji. Po E_UNEXPECTED przejść do odczytu stanu dystrybucji z Windows. Nie powtarzać serii poleceń Linuksa. Liczby oznaczają komunikaty, a nie odrębne awarie. |
| Pojawiły się błędy importu peft, brak metadanych bitsandbytes i runtime_busy. | Sprawdzić ścieżkę interpretera, środowisko i właściciela procesu przed uruchomieniem kosztownej pracy. Nie instalować pakietów ani nie zwalniać cudzej blokady na podstawie pojedynczego komunikatu. |
| Szukanie plików pod błędnymi ścieżkami i szerokie skany archiwów. | Zacząć od właściwego repo, ograniczyć wyszukiwanie do katalogu i nazwy pliku. Po braku wyniku sprawdzić nazwę i lokalizację. Zachować kod wyjścia pierwotnego procesu przy filtrowaniu logu. |

Raport źródłowy kampanii w katalogu Venoma to `data/training/gemma-remote/pl-redakcja-nf4-20261215/execution-report.json`. Cztery przydziały zamknięto, koszt wstępny 0,440 USD, oceniono 0/24 tur. Brak treningu i recenzji. Jest to stan historyczny raportu, bez bieżącego zapytania do dostawcy.

## Jak ograniczyć liczbę wywołań

- Spośród 2 392 wywołań 625 to wait i 56 to sleep. W 608 krótkich wynikach pojawiło się oczekiwanie na komórkę skryptu. Powtórzenie identycznego odczytu procesu nie oznacza ponownego uruchomienia treningu. Przy dłuższym oczekiwaniu dopasować czas oczekiwania narzędzia zewnętrznego do czasu oczekiwania na proces wewnętrzny.
- 107 wyników miało ponad 12 000 znaków w reprezentacji odczytanej z dziennika. Najpierw agregować na hoście. Podać etap, zmianę liczników, kod i pierwszy istotny błąd. Wczytać dodatkowe linie tylko dla konkretnej hipotezy. Przy monitorowaniu zachować identyfikator procesu i ostatni odczyt. Nie usuwać pełnych logów lokalnych.
- Po zakończeniu niezależnego etapu przekazać stan do świeżego wątku. Minimalny zapis obejmuje cel, repo i rewizję, zmiany bez commitu, ostatni wynik z lokalizacją dowodu, aktywne zasoby, limit, aktualną zgodę oraz następny krok. Nie przepisywać całego przebiegu.

## Wtyczka Venom/Rider

W 11 wywołaniach wystąpiła nazwa SKILL.md. Nie dowodzi to 11 pełnych odczytów. Wersja 0.1.7 miała 9 047 znaków instrukcji głównej. W lokalnej wersji 0.1.8 pozostało 3 665 znaków. Procedury awarii hosta oraz granice i bezpieczeństwo robota są w osobnych referencjach. Zadania Academy mają bezpośrednią ścieżkę do instrukcji modułu. Profil Rider wskazuje moduł robota i nie wyznacza katalogu Academy.

Zmniejszenie długości pliku o około 59,5% dotyczy tekstu instrukcji. Nie zakładać takiego spadku kosztu sesji. Na kolejnym porównywalnym zadaniu sprawdzić liczbę ucięć, kompresji, dodatkowych odczytów i powtórzonych prób bez zmiany warunków oraz wynik wymaganych kontroli. Nie uruchamiać płatnego eksperymentu do pomiaru oszczędności.
