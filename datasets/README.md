# Датасеты миграций кода

Скачаны источники из первой подборки и один корпус COBOL → Java — **COBOL-JavaTrans**. Дата подборки: 11 декабря 2026 года. CMS Pricers, Cob2Java-Bench и исследование COBOL на CodeNet в эту загрузку не входят.

Загрузка и итоговая сверка завершены **12 декабря 2026 года**: **11 наборов, 1 377 загруженных файлов, 42,06 ГБ загрузок**. Вместе с распакованными снимками каталог занимает около **44,78 ГБ**. Все 1 357 архивов Java → Kotlin присутствуют, их MD5 совпадают с Zenodo. Ошибок и незавершённых файлов `.part` нет.

## Хранение после архивации

22 декабря 2026 года данные сохранены вне репозитория в локальном архиве
`~/invariant-cli-archives/datasets-2026-12-22.tar`. Рядом находится
`datasets-2026-12-22.inventory.json` с размерами и SHA-256 всех файлов.
Сводка проверки архива записана в [archive.json](archive.json).

Исходные каталоги также перенесены за пределы репозитория в
`~/invariant-cli-archives/datasets-unpacked/`: их можно использовать напрямую,
не распаковывая TAR. Эта дополнительная локальная копия сохранена для обратимости.

В Git сохранены этот каталог, скрипт загрузки, манифест и результаты проверки.
Каталоги с загруженными данными исключены через `.gitignore`; ссылки ниже
описывают структуру после восстановления. Архив является локальным и в PR не входит.

Для восстановления одного набора в PowerShell, без перезаписи файлов каталога:

```powershell
tar -xf "$HOME/invariant-cli-archives/datasets-2026-12-22.tar" -C datasets pymigbench
```

Для восстановления всех наборов:

```powershell
tar -xf "$HOME/invariant-cli-archives/datasets-2026-12-22.tar" -C datasets `
  bump cobol-javatrans codemenv codeupdatearena java-kotlin js-typescript `
  mig4 migrationbench pymigbench swe-refactor-bench timemachine-bench
```

Если локального архива нет, используйте повторную загрузку по инструкции в конце.

## Где искать данные

- **PyMigBench:** [pymigbench/source/data/migration](pymigbench/source/data/migration). В скачанной версии **321 YAML-файл** с миграциями, API-разметкой и ссылками на коммиты. README проекта заявляет 335 миграций, но в текущем снимке находится 321 файл. Полные исходные репозитории по ссылкам не клонировались. [Источник](https://github.com/ualberta-smr/PyMigBench).
- **MiG.4:** [mig4](mig4). Четыре CSV, по 200 строк, **800 записей** всего. В 797 записях обе стороны `code_before` / `code_after` непустые; в трёх одна сторона пустая. Оригинальные записи сохранены без исправлений. [Источник](https://zenodo.org/records/17665212).
- **Java → Kotlin:** [java-kotlin](java-kotlin). Полный набор из **1 357 ZIP-архивов**, ожидаемый объём **41 449 964 271 байт**. Архивы проектов не распаковываются автоматически. Состояние каждого файла и контрольные суммы записаны в [manifest.json](manifest.json). [Источник](https://zenodo.org/records/4501622).
- **JavaScript → TypeScript:** [js-typescript/data.zip](js-typescript/data.zip). Оригинальный исследовательский архив, **185 620 782 байта**; внутри 7 861 запись ZIP и примерно 1,30 ГБ несжатого содержимого. Архив не распакован. Это артефакт исследования, а не подтверждённая таблица пар кода. [Источник](https://zenodo.org/records/13905691).
- **SWE-Refactor-Bench:** [swe-refactor-bench/source/tasks](swe-refactor-bench/source/tasks). **20 задач** на смену языка, фреймворка, платформы или сборки; исходные артефакты и средства оценки находятся в снимке репозитория. [Источник](https://github.com/Einsia/SWE-Refactor-Bench).
- **MigrationBench:** [migrationbench/full/test.csv](migrationbench/full/test.csv), **5 102 репозитория**; [migrationbench/selected/test.csv](migrationbench/selected/test.csv), **300 репозиториев**. Selected является подмножеством full. CSV содержат адреса и базовые коммиты, а не исходники всех проектов. Средства оценки: [migrationbench/source](migrationbench/source). [Источник](https://github.com/amazon-science/MigrationBench).
- **TimeMachine-bench:** [timemachine-bench/source/benchmark/data/v1](timemachine-bench/source/benchmark/data/v1). Валидные JSONL: **1 145 full**, **100 verified**, **100 random**. Это определения задач; проекты и Docker-окружения при скачивании не собирались. [Источник](https://github.com/tohoku-nlp/timemachine-bench).
- **BUMP:** [bump/source/data/benchmark](bump/source/data/benchmark). **571 JSON-файл** воспроизводимых поломок при обновлении зависимостей. Скачаны также сопутствующие данные и инструменты репозитория. Docker-образы размером более 250 ГБ не загружались. [Источник](https://github.com/chains-project/bump).
- **CODEMENV:** [codemenv/source/eval_data](codemenv/source/eval_data). `easy_code.jsonl`: **396**, `hard_code.jsonl`: **191**, `java_code.jsonl`: **335** записей; `single_code_id.jsonl`: **396**, `combine_code_id.jsonl`: **191**. Это разные представления подзадач; суммировать все пять файлов как независимые миграции нельзя. [Источник](https://github.com/xdshen-ai/Benchmark-of-Code-Migration).
- **CodeUpdateArena:** [codeupdatearena/arena-ungrouped.jsonl](codeupdatearena/arena-ungrouped.jsonl). **670 записей** синтетического бенчмарка обновлений API с задачами и тестами. [Источник](https://huggingface.co/datasets/leo-liuzy/CodeUpdateArena).
- **COBOL-JavaTrans:** [cobol-javatrans/COBOL-JavaTrans.jsonl](cobol-javatrans/COBOL-JavaTrans.jsonl). **143 записи**, во всех есть `COBOL_canonical_solution`, `Java_canonical_solution` и тесты обеих сторон. Алгоритмические задачи на основе HumanEval, а не исторические корпоративные миграции. [Источник](https://github.com/COBOL-Coder/COBOL-Coder).

## Происхождение и проверка

[manifest.json](manifest.json) содержит URL загрузок, зафиксированные Git/Hugging Face ревизии, размер каждого файла, SHA-256 и MD5. Для Zenodo MD5 сверяется с опубликованным значением. GitHub-снимки сохранены в `source.zip` и распакованы в `source/`; оригинальные лицензии и README сохранены внутри. Лицензия снимка не заменяет лицензии исходных проектов. Явная лицензия данных CODEMENV не установлена.

[verification.json](verification.json) содержит результаты чтения CSV/JSONL и подсчёта локальных записей. Загруженный код не исполнялся, тестовые окружения не запускались. Содержимое исходных датасетов не редактировалось.

PolyMigBench не включён: указанный авторами GitHub-репозиторий возвращал 404 при проверке доступности.

## Повторная загрузка

```powershell
python datasets/download_datasets.py
```

Для отдельного источника, например для продолжения большого архива:

```powershell
python datasets/download_datasets.py --only java-kotlin
```

Загрузка возобновляется с файлов `.part`. Уже скачанные файлы учитываются по манифесту. Обращения к Zenodo ограничиваются по частоте; при HTTP 429 учитывается `Retry-After`.
