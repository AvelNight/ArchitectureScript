## Генерация схемы PlantUML из конфигурации YAML

Скрипт `generate_architecture_diagram.py` парсит файл `architecture_config.yaml`, генерирует PlantUML (`.puml`) и рендерит изображение (SVG/PNG) через сервер, локальный JAR или Docker.

### Установка зависимостей

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### Быстрый старт (SVG через Kroki по умолчанию)

```bash
python generate_architecture_diagram.py \
  --config architecture_config.yaml \
  --out-puml out/architecture.puml \
  --format svg \
  --out-svg out/architecture.svg
```

По умолчанию используется рендерер `server` и сервер `https://kroki.io/plantuml`.

### Параметры рендера
- `--format {svg,png}`: формат вывода (по умолчанию `svg`).
- `--renderer {server,local,docker}`: способ рендера (по умолчанию `server`).
- `--plantuml-server URL`: базовый URL PlantUML сервера для `--renderer=server` (по умолчанию `https://kroki.io/plantuml`).
- `--plantuml-jar PATH`: путь к `plantuml.jar` для `--renderer=local`.
- `--java-cmd CMD`: команда Java для `--renderer=local` (по умолчанию `java`).
- `--docker-image IMG`: Docker-образ для `--renderer=docker` (по умолчанию `plantuml/plantuml:latest`).
- `--docker-cmd CMD`: команда Docker (по умолчанию `docker`).
- `--no-render`: пропустить рендер изображения, сгенерировать только `.puml`.

### Примеры
- Рендер SVG через Kroki (server):
```bash
python generate_architecture_diagram.py --format svg --out-svg out/architecture.svg
```
- Рендер PNG через Kroki:
```bash
python generate_architecture_diagram.py --format png --out-png out/architecture.png
```
- Локальный рендер через JAR (нужна Java):
```bash
python generate_architecture_diagram.py --renderer local --plantuml-jar plantuml.jar --format svg --out-svg out/architecture.svg
```
- Рендер через Docker:
```bash
python generate_architecture_diagram.py --renderer docker --format svg --out-svg out/architecture.svg
```

### Примечания по визуализации
- Узлы группируются по зонам из `network_zones` и по `zone` у внутренних компонентов.
- Цвета стрелок по статусу потока: 
  - действующий — зелёный, 
  - новый — синий, 
  - изменяется — оранжевый, 
  - deny — красный.
- Поддерживаются ad-hoc узлы в потоках с `destination`/`source` в виде словаря `{ name, ips }`.


