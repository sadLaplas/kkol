import html
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Action:
    text: str
    message: str = ""
    target_label: str | None = None
    is_final: bool = False


@dataclass
class Room:
    label: str
    title: str
    description_lines: list[str] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)

    @property
    def description(self) -> str:
        return "\n".join(self.description_lines).strip()


ROOM71_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$")
ROOM71_LABEL_RE = re.compile(r"^\[(.+?)\]\s*$")
ACTION71_WITH_TARGET_RE = re.compile(r"^\*\s*(.+?)(?:\.\s*(.+?))?\s*\[(.+?)\]\s*$")
ACTION71_FINAL_RE = re.compile(r"^\*\s*(.+?)\.\s*(.+?)\s*$")


def parse_game_format_71(text: str) -> dict[str, Room]:
    rooms: dict[str, Room] = {}
    current_room: Room | None = None
    pending_title: str | None = None

    lines = text.splitlines()
    i = 0

    while i < len(lines):
        line = lines[i].strip()

        if not line:
            i += 1
            continue

        title_match = ROOM71_TITLE_RE.match(line)
        if title_match:
            pending_title = title_match.group(1).strip()
            i += 1

            while i < len(lines) and not lines[i].strip():
                i += 1

            if i >= len(lines):
                raise ValueError("После заголовка комнаты отсутствует метка.")

            label_line = lines[i].strip()
            label_match = ROOM71_LABEL_RE.match(label_line)
            if not label_match:
                raise ValueError(
                    f"Ожидалась метка комнаты вида [label] после заголовка '{pending_title}', получено: {label_line}"
                )

            label = label_match.group(1).strip()
            current_room = Room(label=label, title=pending_title)
            rooms[label] = current_room
            pending_title = None
            i += 1
            continue

        if current_room is None:
            raise ValueError(f"Строка вне комнаты: {line}")

        action_match = ACTION71_WITH_TARGET_RE.match(line)
        if action_match:
            action_text, message, target = action_match.groups()
            current_room.actions.append(
                Action(
                    text=action_text.strip(),
                    message=(message or "").strip(),
                    target_label=target.strip(),
                    is_final=False,
                )
            )
            i += 1
            continue

        final_match = ACTION71_FINAL_RE.match(line)
        if final_match and "[" not in line and "]" not in line:
            action_text, message = final_match.groups()
            current_room.actions.append(
                Action(
                    text=action_text.strip(),
                    message=message.strip(),
                    target_label=None,
                    is_final=True,
                )
            )
            i += 1
            continue

        current_room.description_lines.append(line)
        i += 1

    if not rooms:
        raise ValueError("Не удалось распарсить формат 7.1: комнаты не найдены.")

    validate_rooms(rooms)
    return rooms


ROOM72_RE = re.compile(r"^Комната\s+#(\d+)\s*$")
ACTION72_TO_ROOM_RE = re.compile(r"^(Проход.+?)\.\s*(.+?)\s*\(#(\d+)\)\s*$")
ACTION72_FINAL_RE = re.compile(r"^(Проход.+?)\.\s*(.+?)\s*$")


def parse_game_format_72(text: str) -> dict[str, Room]:
    rooms: dict[str, Room] = {}
    current_room: Room | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        room_match = ROOM72_RE.match(line)
        if room_match:
            room_id = room_match.group(1)
            current_room = Room(label=room_id, title=f"Комната №{room_id}")
            rooms[room_id] = current_room
            continue

        if current_room is None:
            raise ValueError(f"Строка вне комнаты: {line}")

        action_match = ACTION72_TO_ROOM_RE.match(line)
        if action_match:
            action_text, action_message, target_room = action_match.groups()
            current_room.actions.append(
                Action(
                    text=action_text.strip(),
                    message=action_message.strip(),
                    target_label=target_room.strip(),
                    is_final=False,
                )
            )
            continue

        final_match = ACTION72_FINAL_RE.match(line)
        if final_match and "(#" not in line:
            action_text, action_message = final_match.groups()
            current_room.actions.append(
                Action(
                    text=action_text.strip(),
                    message=action_message.strip(),
                    target_label=None,
                    is_final=True,
                )
            )
            continue

        current_room.description_lines.append(line)

    if not rooms:
        raise ValueError("Не удалось распарсить формат 7.2: комнаты не найдены.")

    validate_rooms(rooms)
    return rooms


def detect_format(text: str) -> str:
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if ROOM72_RE.match(line):
            return "7.2"
        if ROOM71_TITLE_RE.match(line):
            return "7.1"
    raise ValueError("Не удалось определить формат игры.")


def parse_game(text: str) -> dict[str, Room]:
    game_format = detect_format(text)
    if game_format == "7.1":
        return parse_game_format_71(text)
    if game_format == "7.2":
        return parse_game_format_72(text)
    raise ValueError(f"Неподдерживаемый формат: {game_format}")


def validate_rooms(rooms: dict[str, Room]) -> None:
    for room in rooms.values():
        for action in room.actions:
            if not action.is_final and action.target_label not in rooms:
                raise ValueError(
                    f"Комната '{room.label}' ссылается на несуществующую комнату '{action.target_label}'"
                )


def sort_room_labels(rooms: dict[str, Room]) -> list[str]:
    def sort_key(label: str):
        if re.fullmatch(r"\d+", label):
            return (0, int(label))
        return (1, label)
    return sorted(rooms.keys(), key=sort_key)


def choose_start_room(rooms: dict[str, Room]) -> str:
    if "1" in rooms:
        return "1"
    return next(iter(rooms))


def run_terminal_game(rooms: dict[str, Room], start_label: str | None = None) -> None:
    current_label = start_label or choose_start_room(rooms)

    while True:
        room = rooms[current_label]

        print()
        print(room.title)
        print()
        if room.description:
            print(room.description)
            print()

        if not room.actions:
            print("Действий нет. Игра окончена.")
            return

        for idx, action in enumerate(room.actions, start=1):
            print(f"{idx}. {action.text}")

        print()
        choice_raw = input("> ").strip()

        if choice_raw.lower() in {"q", "quit", "exit", "выход"}:
            print("Выход из игры.")
            return

        if not choice_raw.isdigit():
            print("Введите номер действия.")
            continue

        choice = int(choice_raw)
        if choice < 1 or choice > len(room.actions):
            print("Нет такого действия.")
            continue

        action = room.actions[choice - 1]
        if action.message:
            print()
            print(action.message)

        if action.is_final:
            return

        current_label = action.target_label


def normalize_node_id(label: str) -> str:
    if re.fullmatch(r"\d+", label):
        return label
    safe = re.sub(r"[^a-zA-Z0-9_]", "_", label)
    if re.fullmatch(r"[0-9].*", safe):
        safe = f"room_{safe}"
    return safe


def dot_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def generate_dot(rooms: dict[str, Room]) -> str:
    lines = [
        "digraph GameWorld {",
        "    rankdir=TB;",
        '    graph [fontname="Arial"];',
        '    node [shape=circle, fontname="Arial"];',
        '    edge [fontname="Arial"];',
        "",
    ]

    ordered_labels = sort_room_labels(rooms)
    for label in ordered_labels:
        room = rooms[label]
        node_id = normalize_node_id(room.label)
        node_label = room.label if re.fullmatch(r"\d+", room.label) else room.title
        lines.append(f'    {node_id} [label="{dot_escape(node_label)}"];')

    lines.append('    END [label="END", shape=doublecircle, style=filled, fillcolor="limegreen"];')
    lines.append("")

    for label in ordered_labels:
        room = rooms[label]
        from_node = normalize_node_id(room.label)
        for action in room.actions:
            edge_label = dot_escape(action.text)
            if action.is_final:
                lines.append(f'    {from_node} -> END [label="{edge_label}"];')
            else:
                to_node = normalize_node_id(action.target_label)
                lines.append(f'    {from_node} -> {to_node} [label="{edge_label}"];')

    lines.append("}")
    return "\n".join(lines)


def export_dot_file(rooms: dict[str, Room], output_path: Path) -> None:
    output_path.write_text(generate_dot(rooms), encoding="utf-8")


def try_generate_svg_from_dot(dot_path: Path, svg_path: Path) -> bool:
    dot_exe = shutil.which("dot")
    if not dot_exe:
        return False
    try:
        subprocess.run([dot_exe, "-Tsvg", str(dot_path), "-o", str(svg_path)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return True
    except Exception:
        return False


def room_filename(label: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_]", "_", label)
    return f"room_{safe}.html"


def has_final_actions(rooms: dict[str, Room]) -> bool:
    return any(action.is_final for room in rooms.values() for action in room.actions)


def build_css() -> str:
    return """
:root {
    --bg: #08111f;
    --panel: #0d1728;
    --text: #e8eef7;
    --muted: #9fb0c7;
    --accent: #4d9cff;
    --accent-2: #7cc4ff;
    --success: #34d058;
    --border: #22324d;
}
* { box-sizing: border-box; }
body {
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--text);
    font-family: Arial, Helvetica, sans-serif;
    line-height: 1.6;
}
.container {
    max-width: 1000px;
    margin: 0 auto;
    padding: 32px 20px 48px;
}
.card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 24px;
    margin-bottom: 24px;
    box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25);
}
h1, h2 { color: var(--accent); margin-top: 0; }
p { margin: 0 0 16px 0; }
.actions { margin: 0; padding-left: 24px; }
.actions li { margin: 10px 0; }
a { color: var(--accent); text-decoration: none; font-weight: bold; }
a:hover { color: var(--accent-2); text-decoration: underline; }
.nav { margin-bottom: 20px; }
.muted { color: var(--muted); }
.success { color: var(--success); font-weight: bold; }
.graph-box {
    overflow-x: auto;
    background: #fff;
    border-radius: 12px;
    padding: 16px;
}
.graph-box img {
    max-width: 100%;
    height: auto;
    display: block;
}
.code-box {
    white-space: pre-wrap;
    word-break: break-word;
    background: #06101d;
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
    color: #d6e2f0;
    overflow-x: auto;
}
.footer-note {
    margin-top: 24px;
    color: var(--muted);
    font-size: 14px;
}
""".strip()


def build_page_shell(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang=\"ru\">
<head>
    <meta charset=\"UTF-8\">
    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">
    <title>{html.escape(title)}</title>
    <link rel=\"stylesheet\" href=\"style.css\">
</head>
<body>
    <div class=\"container\">{body}</div>
</body>
</html>
"""


def build_index_html(rooms: dict[str, Room], has_svg: bool) -> str:
    ordered_labels = sort_room_labels(rooms)
    room_links = "\n".join(
        f'<li><a href="{room_filename(label)}">{html.escape(rooms[label].title)}</a></li>'
        for label in ordered_labels
    )
    start_label = choose_start_room(rooms)

    if has_svg:
        graph_block = """
<div class=\"card\">
    <h2>Граф игрового мира</h2>
    <div class=\"graph-box\">
        <img src=\"graph.svg\" alt=\"Граф игрового мира\">
    </div>
</div>
""".strip()
    else:
        dot_code = html.escape(generate_dot(rooms))
        graph_block = f"""
<div class=\"card\">
    <h2>Graphviz Dot</h2>
    <p class=\"muted\">SVG не сгенерирован автоматически, потому что утилита <code>dot</code> не найдена. Но файл <code>graph.dot</code> уже создан.</p>
    <div class=\"code-box\">{dot_code}</div>
</div>
""".strip()

    body = f"""
<div class=\"card\">
    <h1>Текстовая игра</h1>
    <p>HTML-проект, сгенерированный из описания игрового мира.</p>
    <p><a href=\"{room_filename(start_label)}\">Начать игру</a></p>
</div>
<div class=\"card\">
    <h2>Комнаты</h2>
    <ul class=\"actions\">{room_links}</ul>
</div>
{graph_block}
<div class=\"footer-note\">Сгенерированы страницы комнат, файл <code>graph.dot</code> и, если установлен Graphviz, файл <code>graph.svg</code>.</div>
"""
    return build_page_shell("Текстовая игра", body)


def build_room_html(room: Room) -> str:
    description_html = ""
    if room.description:
        paragraphs = "".join(
            f"<p>{html.escape(line)}</p>"
            for line in room.description.split("\n")
            if line.strip()
        )
        description_html = paragraphs

    actions_items: list[str] = []
    for action in room.actions:
        if action.is_final:
            href = "end.html"
        else:
            href = room_filename(action.target_label)

        link_text = action.text
        if action.message:
            link_text += ". " + action.message
        actions_items.append(f'<li><a href="{href}">{html.escape(link_text)}</a></li>')

    actions_html = "\n".join(actions_items)
    body = f"""
<div class=\"nav\"><a href=\"index.html\">← На главную</a></div>
<div class=\"card\">
    <h1>{html.escape(room.title)}</h1>
    {description_html}
    <ul class=\"actions\">{actions_html}</ul>
</div>
"""
    return build_page_shell(room.title, body)


def build_end_html() -> str:
    body = """
<div class=\"nav\"><a href=\"index.html\">← На главную</a></div>
<div class=\"card\">
    <h1 class=\"success\">Вы выбрались из лабиринта!</h1>
    <p>Поздравляем, игра успешно завершена.</p>
    <p><a href=\"index.html\">Вернуться на главную</a></p>
</div>
"""
    return build_page_shell("Конец игры", body)


def export_html_project(rooms: dict[str, Room], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    dot_path = output_dir / "graph.dot"
    svg_path = output_dir / "graph.svg"

    export_dot_file(rooms, dot_path)
    has_svg = try_generate_svg_from_dot(dot_path, svg_path)

    (output_dir / "style.css").write_text(build_css(), encoding="utf-8")
    (output_dir / "index.html").write_text(build_index_html(rooms, has_svg), encoding="utf-8")

    for label in sort_room_labels(rooms):
        room = rooms[label]
        (output_dir / room_filename(label)).write_text(build_room_html(room), encoding="utf-8")

    if has_final_actions(rooms):
        (output_dir / "end.html").write_text(build_end_html(), encoding="utf-8")


def load_rooms_from_file(input_file: str) -> dict[str, Room]:
    return parse_game(Path(input_file).read_text(encoding="utf-8"))


def print_usage() -> None:
    print("Использование:")
    print("  python main.py play [input_file]")
    print("  python main.py dot  [input_file] [output_dot_file]")
    print("  python main.py html [input_file] [output_dir]")


def main() -> None:
    if len(sys.argv) < 2:
        print_usage()
        return

    mode = sys.argv[1].lower()

    if mode == "play":
        input_file = sys.argv[2] if len(sys.argv) >= 3 else "game.txt"
        rooms = load_rooms_from_file(input_file)
        run_terminal_game(rooms)
    elif mode == "dot":
        input_file = sys.argv[2] if len(sys.argv) >= 3 else "game.txt"
        output_dot = Path(sys.argv[3]) if len(sys.argv) >= 4 else Path("graph.dot")
        rooms = load_rooms_from_file(input_file)
        export_dot_file(rooms, output_dot)
        print(f"DOT-файл сохранён: {output_dot}")
    elif mode == "html":
        input_file = sys.argv[2] if len(sys.argv) >= 3 else "game.txt"
        output_dir = Path(sys.argv[3]) if len(sys.argv) >= 4 else Path("site")
        rooms = load_rooms_from_file(input_file)
        export_html_project(rooms, output_dir)
        print(f"HTML-проект сгенерирован в папку: {output_dir}")
    else:
        print_usage()


if __name__ == "__main__":
    main()