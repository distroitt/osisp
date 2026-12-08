# Лабораторная работа № 6. Вариант 1

Консольная утилита Windows ищет подразделы реестра по фрагменту имени без учёта регистра. Программа выводит полные пути и сохраняет их в CSV.

## Сборка

Нужны Windows и MinGW-w64 с поддержкой C++17 (`g++` в PATH). Для тестов и эксперимента нужен Python 3.9 или новее. Команды запускаются из папки `lab06-system` в PowerShell.

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1
python -m unittest discover -s tests -v
~~~

## Запуск

~~~powershell
.\build\lab06.exe seed 004 demo1 individual
.\build\lab06.exe search 'HKCU\Software\OSiSP\Lab06\Student_004\Run_demo1' mAtCh 6 .\build\matches.csv
~~~

- `seed <STUDENT_ID> <RUN_ID> <standard|individual>` создаёт учебное дерево. Допустимы идентификаторы студента от `001` до `032`. В `RUN_ID` можно использовать до 64 латинских букв, цифр, подчёркиваний и дефисов. Для повторной генерации выберите новый `RUN_ID`.
- `search <раздел> <образец> <глубина> <CSV>` перечисляет потомков заданного раздела. Корневые разделы можно указывать полным именем или сокращением `HKCU`, `HKLM`, `HKCR`, `HKU`, `HKCC`. Пути и образцы с пробелами заключайте в кавычки.
- Начальный раздел имеет глубину 0 и не участвует в сопоставлении. При пределе 0 CSV содержит только заголовок. Проверяются имена подразделов, включая подразделы на предельной глубине.
- CSV содержит столбец `path` и записывается в UTF-8 с BOM. При успешном обходе существующий выходной CSV перезаписывается. Строки журнала в stderr содержат время, операцию, объект, результат и код ошибки при наличии.
- Код завершения 0 означает успех, 1 — ошибку выполнения, 2 — неверные аргументы.

## Windows API и область записи

| API | Назначение |
| --- | --- |
| [RegOpenKeyExW](https://learn.microsoft.com/windows/win32/api/winreg/nf-winreg-regopenkeyexw), [RegEnumKeyExW](https://learn.microsoft.com/windows/win32/api/winreg/nf-winreg-regenumkeyexw), [RegCloseKey](https://learn.microsoft.com/windows/win32/api/winreg/nf-winreg-regclosekey) | Открытие раздела для перечисления, чтение имён подразделов и освобождение дескрипторов |
| [CompareStringOrdinal](https://learn.microsoft.com/windows/win32/api/stringapiset/nf-stringapiset-comparestringordinal) | Сравнение фрагментов имён без учёта регистра |
| [RegCreateKeyExW](https://learn.microsoft.com/windows/win32/api/winreg/nf-winreg-regcreatekeyexw) | Создание учебного дерева |
| [QueryPerformanceCounter](https://learn.microsoft.com/windows/win32/api/profileapi/nf-profileapi-queryperformancecounter), [QueryPerformanceFrequency](https://learn.microsoft.com/windows/win32/api/profileapi/nf-profileapi-queryperformancefrequency) | Измерение времени обхода и экспорта |
| [CreateFileW](https://learn.microsoft.com/windows/win32/api/fileapi/nf-fileapi-createfilew), [WriteFile](https://learn.microsoft.com/windows/win32/api/fileapi/nf-fileapi-writefile), [CloseHandle](https://learn.microsoft.com/windows/win32/api/handleapi/nf-handleapi-closehandle) | Запись и закрытие выходного CSV |
| [FormatMessageW](https://learn.microsoft.com/windows/win32/api/winbase/nf-winbase-formatmessagew) | Получение системного описания ошибки |

Режим поиска запрашивает только `KEY_ENUMERATE_SUB_KEYS`. Режим генерации создаёт учебное дерево под `HKCU\Software\OSiSP\Lab06\Student_<STUDENT_ID>\Run_<RUN_ID>`. Раздел `Run_…` и его потомки создаются как временные ключи Windows и удаляются при выгрузке пользовательской ветви реестра. Повторный запуск с занятым `RUN_ID` возвращает ошибку, дерево сохраняется. Права администратора для работы с учебной ветвью не требуются. Чтение других ветвей ограничено правами текущего пользователя.

## Воспроизведение эксперимента

Сборка программы описана выше. Следующие команды записывают новые измерения и графики в папку `build`, сохраняя исходные результаты.

~~~powershell
python scripts/experiment.py --student 004 --output build/experiment
python -m pip install -r scripts/requirements.txt
python scripts/plot.py --data build/experiment/measurements.csv --output build/experiment
~~~

Скрипт создаёт два дерева с `STUDENT_ID=004` и `SEED=1388`. Стандартное дерево содержит 138 подразделов, индивидуальное — 184. Для каждого дерева выполняются по три запуска на глубинах 2, 4 и 6 с образцом `mAtCh`. Время обхода включает работу с реестром, сравнение имён и накопление результатов. Время экспорта измеряется отдельно и включает формирование UTF-8 CSV и запись файла. Печать совпадений и сортировка путей выполняются вне обоих интервалов. После замеров скрипт сверяет все пути и счётчики отдельным обходом реестра.

Для дополнительного эксперимента задайте параметры в `--depths`, `--pattern` и `--repeats`. Например, `--depths 1 3 5 --pattern node --repeats 3`. Программа `search` принимает Unicode-образцы. Скрипт эксперимента принимает ASCII-образцы для проверки по синтетическим именам.

- [Исходные измерения](data/measurements.csv), [средние показатели](data/summary.csv), [параметры среды](data/environment.txt)
- [Журнал 18 запусков и двух генераций](data/experiment.log), [пример выгрузки индивидуального дерева](data/sample_matches.csv)
- [График времени поиска](diagrams/search_time.png), [график числа совпадений](diagrams/matches.png)
- [Скрипт построения графиков](scripts/plot.py), [редактируемая схема обхода Mermaid](diagrams/search.mmd)
