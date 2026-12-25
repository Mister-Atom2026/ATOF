"""Offline city websites and browser for the in-game phone."""
from dataclasses import dataclass
from pathlib import Path
import sys

import pygame


LANGUAGES = ("Українська", "English", "Русский", "Español", "Deutsch", "Français")

# Each row follows LANGUAGES. Brand names stay the same in every language.
TEXT = {
    "internet": ("Інтернет", "Internet", "Интернет", "Internet", "Internet", "Internet"),
    "search": ("Пошук", "Search", "Поиск", "Buscar", "Suchen", "Rechercher"),
    "placeholder": ("Пошук сайтів Moggle", "Search Moggle sites", "Поиск сайтов Moggle", "Buscar sitios Moggle", "Moggle-Sites suchen", "Chercher sur Moggle"),
    "sites": ("Сайти міста", "City websites", "Сайты города", "Sitios de la ciudad", "Stadtseiten", "Sites de la ville"),
    "results": ("Результати пошуку", "Search results", "Результаты поиска", "Resultados", "Suchergebnisse", "Résultats"),
    "empty": ("Нічого не знайдено", "No results found", "Ничего не найдено", "Sin resultados", "Keine Ergebnisse", "Aucun résultat"),
    "back": ("Назад", "Back", "Назад", "Atrás", "Zurück", "Retour"),
    "home": ("Головна", "Home", "Главная", "Inicio", "Start", "Accueil"),
    "close": ("Закрити", "Close", "Закрыть", "Cerrar", "Schließen", "Fermer"),
    "hint": ("Миша або Tab / Enter · Esc — закрити", "Mouse or Tab / Enter · Esc to close", "Мышь или Tab / Enter · Esc — закрыть", "Ratón o Tab / Enter · Esc para cerrar", "Maus oder Tab / Enter · Esc schließt", "Souris ou Tab / Entrée · Échap ferme"),
    "news_desc": ("Останні події Вишневого", "The latest from Vyshneve", "Последние события Вишневого", "Últimas noticias de Vyshneve", "Aktuelles aus Wyschnewe", "Dernières nouvelles de Vyshneve"),
    "uwst_desc": ("Офіційні повідомлення міської служби", "Official city service notices", "Официальные сообщения городской службы", "Avisos oficiales del servicio municipal", "Offizielle Mitteilungen der Stadt", "Communiqués officiels du service municipal"),
    "motors_desc": ("Каталог автомобілів міста", "City vehicle catalogue", "Каталог автомобилей города", "Catálogo de vehículos", "Katalog der Stadtfahrzeuge", "Catalogue automobile de la ville"),
    "bank_desc": ("Особисті фінанси та банківські послуги", "Personal finance and banking", "Личные финансы и банковские услуги", "Finanzas y servicios bancarios", "Finanzen und Bankdienste", "Finances et services bancaires"),
    "homes_desc": ("Житло й оголошення про нерухомість", "Homes and property listings", "Жильё и объявления о недвижимости", "Viviendas e inmuebles", "Wohnungen und Immobilien", "Logements et immobilier"),
    "jobs_desc": ("Вакансії та робота у Вишневому", "Jobs and work in Vyshneve", "Вакансии и работа в Вишневом", "Empleo en Vyshneve", "Jobs in Wyschnewe", "Emplois à Vyshneve"),
    "weather_desc": ("Міський прогноз погоди", "City weather forecast", "Городской прогноз погоды", "Pronóstico local", "Lokale Wettervorhersage", "Météo locale"),
    "food_desc": ("Кав’ярні та міські заклади", "Cafés and local eateries", "Кафе и городские заведения", "Cafeterías y restaurantes", "Cafés und Lokale", "Cafés et restaurants"),
    "events_desc": ("Афіша та події міста", "City events and listings", "Афиша и события города", "Eventos de la ciudad", "Veranstaltungen der Stadt", "Événements de la ville"),
    "forum_desc": ("Розмови мешканців Вишневого", "Conversations among city residents", "Разговоры жителей Вишневого", "Conversaciones vecinales", "Gespräche der Einwohner", "Discussions des habitants"),
    "crime": ("Повідомлено про правопорушення у Вишневому", "Incident reported in Vyshneve", "Сообщается о правонарушении в Вишневом", "Incidente registrado en Vyshneve", "Vorfall in Wyschnewe gemeldet", "Incident signalé à Vyshneve"),
    "crime_body": ("У місті зафіксовано новий інцидент. Редакція стежить за подальшими подіями.", "A new incident has been reported in the city. We will follow developments.", "В городе зафиксирован новый инцидент. Редакция следит за событиями.", "Se ha registrado un incidente. Seguiremos los acontecimientos.", "Ein neuer Vorfall wurde gemeldet. Wir verfolgen die Entwicklung.", "Un nouvel incident a été signalé. Nous suivrons la suite."),
    "rescue": ("Мешканців захистили від бандитів", "Residents protected from bandits", "Жителей защитили от бандитов", "Vecinos protegidos de los bandidos", "Einwohner vor Banditen geschützt", "Des habitants protégés des bandits"),
    "rescue_body": ("Завдяки втручанню небезпека для мешканців минула. Містяни дякують за допомогу.", "An intervention helped end the danger to residents. Locals are grateful for the help.", "Благодаря вмешательству опасность для жителей миновала. Горожане благодарят за помощь.", "La intervención puso fin al peligro. Los vecinos agradecen la ayuda.", "Durch das Eingreifen endete die Gefahr für die Einwohner. Die Stadt dankt für die Hilfe.", "Une intervention a mis fin au danger. Les habitants remercient pour cette aide."),
    "mission": ("Після нічної доставки містяни дякують за допомогу", "Residents thank their helper after the night delivery", "После ночной доставки горожане благодарят за помощь", "Los vecinos agradecen la ayuda tras la entrega nocturna", "Einwohner danken nach der Nachtlieferung", "Les habitants remercient après la livraison de nuit"),
    "mission_body": ("Банду знешкоджено. Мешканців захистили від насильства та крадіжок, і вони дякують за допомогу.", "The gang has been stopped. Residents are safe from its violence and theft and are grateful for the help.", "Банда обезврежена. Жителей защитили от насилия и краж, и они благодарят за помощь.", "La banda fue detenida. Los vecinos están a salvo de sus robos y violencia y agradecen la ayuda.", "Die Bande wurde gestoppt. Die Einwohner sind vor Gewalt und Diebstahl geschützt und danken für die Hilfe.", "Le groupe a été arrêté. Les habitants sont protégés de ses violences et de ses vols et remercient pour cette aide."),
    "honor": ("Добрий вчинок помітили у Вишневому", "A good deed noticed in Vyshneve", "Добрый поступок заметили в Вишневом", "Una buena acción en Vyshneve", "Gute Tat in Wyschnewe bemerkt", "Une bonne action remarquée à Vyshneve"),
    "honor_body": ("Допомога людям зміцнює довіру в громаді.", "Helping others builds trust in the community.", "Помощь людям укрепляет доверие в сообществе.", "Ayudar a los demás fortalece la confianza.", "Hilfe für andere stärkt das Vertrauen.", "Aider les autres renforce la confiance."),
    "honor_label": ("Честь", "Honor", "Честь", "Honor", "Ehre", "Honneur"),
    "respect": ("Повага", "Respect", "Уважение", "Respeto", "Respekt", "Respect"),
    "patrols": ("Частка UWST у новому потоці", "UWST share of new traffic", "Доля UWST в новом потоке", "Proporción UWST del tráfico nuevo", "UWST-Anteil am neuen Verkehr", "Part UWST du nouveau trafic"),
    "peace": ("Мирні дні поспіль", "Consecutive peaceful days", "Мирные дни подряд", "Días pacíficos seguidos", "Friedliche Tage in Folge", "Jours paisibles consécutifs"),
    "welcome": ("Вітаємо на міському порталі. Тут можна переглядати сайти Вишневого.", "Welcome to the city portal. Explore websites across Vyshneve.", "Добро пожаловать на городской портал. Здесь доступны сайты Вишневого.", "Bienvenido al portal. Explora los sitios de Vyshneve.", "Willkommen im Stadtportal. Entdecke die Seiten von Wyschnewe.", "Bienvenue sur le portail. Découvrez les sites de Vyshneve."),
}


@dataclass(frozen=True)
class Site:
    name: str
    domain: str
    description: str
    color: tuple


SITES = (
    Site("Vyshneve News", "news.vyshneve", "news_desc", (203, 65, 64)),
    Site("UWST", "uwst.vyshneve", "uwst_desc", (44, 92, 157)),
    Site("V-Motors", "motors.vyshneve", "motors_desc", (222, 131, 48)),
    Site("Triple1 Bank", "bank.vyshneve", "bank_desc", (39, 128, 100)),
    Site("Cherry Home", "home.vyshneve", "homes_desc", (143, 79, 151)),
    Site("WorkPoint", "work.vyshneve", "jobs_desc", (53, 119, 150)),
    Site("V-Weather", "weather.vyshneve", "weather_desc", (42, 142, 180)),
    Site("CityLife", "food.vyshneve", "food_desc", (172, 91, 50)),
    Site("V-Events", "events.vyshneve", "events_desc", (150, 77, 119)),
    Site("Cherry Forum", "forum.vyshneve", "forum_desc", (81, 109, 153)),
)
NEWS_KINDS = {"crime", "rescue", "mission", "honor"}


def tr(key, language):
    index = LANGUAGES.index(language) if language in LANGUAGES else 1
    return TEXT[key][index]


class CityNews:
    """A bounded, saveable list of narrative events, newest first."""

    def __init__(self, data=None):
        data = data if isinstance(data, dict) else {}
        self.entries = []
        for entry in data.get("entries", []) if isinstance(data.get("entries"), list) else []:
            if (isinstance(entry, dict) and isinstance(entry.get("kind"), str)
                    and entry["kind"] in NEWS_KINDS):
                self.entries.append({"kind": entry["kind"], "day": self._number(entry.get("day"))})
        self.entries = self.entries[:100]
        self.peace_days = self._number(data.get("peace_days"))
        self.mission_reported = data.get("mission_reported") is True

    @staticmethod
    def _number(value):
        return max(0, min(2**31 - 1, value)) if type(value) is int else 0

    def publish(self, kind, day):
        if kind not in NEWS_KINDS:
            return
        if kind == "mission":
            if self.mission_reported:
                return
            self.mission_reported = True
        if kind == "crime":
            self.peace_days = 0
        self.entries.insert(0, {"kind": kind, "day": self._number(day)})
        del self.entries[100:]

    def advance_day(self, had_crime, days=1):
        if days > 0:
            self.peace_days = (max(0, days - 1) if had_crime else self.peace_days + days)

    def to_save_data(self):
        return {"entries": list(self.entries), "peace_days": self.peace_days,
                "mission_reported": self.mission_reported}


def search_sites(query, language):
    words = query.casefold().split()
    if not words:
        return list(range(len(SITES)))
    return [i for i, site in enumerate(SITES)
            if all(word in f"{site.name} {site.domain} {tr(site.description, language)}".casefold()
                   for word in words)]

TEXT.update({
    "motors_info": ("Каталог міських авто. Для перегляду машин відвідайте місцеві гаражі.", "Browse city cars at local garages.", "Каталог городских авто. Машины можно посмотреть в местных гаражах.", "Consulta los coches en los garajes locales.", "Stadtfahrzeuge kannst du in den örtlichen Garagen ansehen.", "Découvrez les voitures dans les garages locaux."),
    "bank_info": ("Ваш баланс", "Your balance", "Ваш баланс", "Tu saldo", "Dein Guthaben", "Votre solde"),
    "homes_info": ("Вишневе · Житлові квартали · Міські пропозиції", "Vyshneve · Residential districts · City listings", "Вишневое · Жилые кварталы · Городские предложения", "Vyshneve · Barrios residenciales · Ofertas", "Wyschnewe · Wohnviertel · Angebote", "Vyshneve · Quartiers résidentiels · Annonces"),
    "jobs_info": ("Місцеві роботодавці шукають працівників. Стежте за оновленнями афіші.", "Local employers are hiring. Check the city listings for updates.", "Местные работодатели ищут сотрудников. Следите за объявлениями.", "Los empleadores locales buscan personal. Consulta los anuncios.", "Lokale Arbeitgeber suchen Personal. Achte auf neue Anzeigen.", "Les employeurs locaux recrutent. Consultez les annonces."),
    "weather_info": ("Поточна погода", "Current weather", "Текущая погода", "Tiempo actual", "Aktuelles Wetter", "Météo actuelle"),
    "food_info": ("Міські кав’ярні вітають відвідувачів. Вишнева кава сьогодні в меню.", "City cafés welcome visitors. Cherry coffee is on today's menu.", "Городские кафе ждут гостей. Сегодня в меню вишнёвый кофе.", "Las cafeterías te esperan. Hoy hay café de cereza.", "Die Cafés freuen sich auf Gäste. Heute gibt es Kirschkaffee.", "Les cafés vous accueillent. Café à la cerise au menu."),
    "events_info": ("Міська афіша · Прогулянки та зустрічі громади", "City calendar · Walks and community gatherings", "Афиша · Прогулки и встречи жителей", "Agenda · Paseos y reuniones vecinales", "Kalender · Spaziergänge und Bürgertreffen", "Agenda · Promenades et rencontres locales"),
    "forum_info": ("Мешканці обговорюють останні події на Vyshneve News.", "Residents discuss the latest stories on Vyshneve News.", "Жители обсуждают события на Vyshneve News.", "Los vecinos comentan las noticias de Vyshneve News.", "Die Einwohner diskutieren Neuigkeiten auf Vyshneve News.", "Les habitants discutent des nouvelles sur Vyshneve News."),
    "no_news": ("Нових повідомлень поки немає.", "No new reports yet.", "Новых сообщений пока нет.", "Aún no hay noticias.", "Noch keine neuen Meldungen.", "Aucune nouvelle pour le moment."),
    "day": ("День", "Day", "День", "Día", "Tag", "Jour"),
})

INFO_KEYS = {2: "motors_info", 3: "bank_info", 4: "homes_info", 5: "jobs_info",
             6: "weather_info", 7: "food_info", 8: "events_info", 9: "forum_info"}


class CityBrowser:
    """Full-screen, offline browser with a modern tabbed chrome. All links stay inside the game."""
    SIZE = (1200, 750)

    # Modern layered charcoal palette (2025/2026 calm-UI style)
    _BG_CHROME = (16, 18, 25)
    _BG_TOOLBAR = (24, 27, 37)
    _BG_CANVAS = (19, 22, 30)
    _BG_CARD = (29, 33, 45)
    _BG_CARD_HOVER = (38, 43, 59)
    _BG_PILL = (37, 42, 57)
    _BG_PILL_HOVER = (49, 56, 76)
    _BG_OMNIBOX = (17, 20, 28)
    _BORDER = (46, 52, 70)
    _BORDER_LIGHT = (66, 75, 99)
    _TEXT = (241, 245, 249)
    _TEXT_MUTED = (148, 163, 184)
    _TEXT_DIM = (100, 116, 139)
    _ACCENT = (56, 189, 248)
    _ACCENT_SOFT = (28, 52, 74)
    _FOCUS = (251, 191, 36)

    _CATEGORY_COLORS = {
        "crime": (239, 68, 68),
        "rescue": (16, 185, 129),
        "mission": (245, 158, 11),
        "honor": (56, 189, 248),
    }

    _BOOKMARK_IDS = (0, 1, 3, 6, 2, 9)

    def __init__(self, font_path=None):
        self.font_path = str(font_path) if font_path else None
        self._ui_font_regular, self._ui_font_medium = self._resolve_ui_fonts()
        self.fonts = {}
        self.open = False
        self.page = ("home",)
        self.history = []
        self.query = ""
        self.editing = False
        self.selected_all = False
        self.scroll = 0
        self.links = []
        self.focus = -1
        self.hover_pos = (-1, -1)
        self.max_scroll = 0
        self._render_key = None
        self._rendered = None

    def _resolve_ui_fonts(self):
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        inter_regular = root / "assets" / "fonts" / "Inter" / "Inter-Regular.ttf"
        inter_medium = root / "assets" / "fonts" / "Inter" / "Inter-Medium.ttf"
        regular = str(inter_regular) if inter_regular.is_file() else self.font_path
        medium = str(inter_medium) if inter_medium.is_file() else regular
        return regular, medium

    def show(self):
        self.open = True
        self.page = ("home",)
        self.history = []
        self.query = ""
        self.editing = False
        self.selected_all = False
        self.scroll = 0
        self.focus = -1
        self.hover_pos = (-1, -1)
        pygame.key.start_text_input()

    def close(self):
        self.open = False
        self.editing = False
        pygame.key.stop_text_input()

    def go(self, page):
        if page != self.page:
            self.history.append(self.page)
            self.page = page
        self.scroll = 0
        self.editing = False
        self.focus = -1

    def back(self):
        if self.history:
            self.page = self.history.pop()
            self.scroll = 0
            self.editing = False
            self.focus = -1
        else:
            self.close()

    def search(self):
        self.go(("results", self.query.strip()))

    def _font(self, size, bold=False):
        key = (size, bool(bold))
        if key not in self.fonts:
            path = self._ui_font_medium if bold else self._ui_font_regular
            self.fonts[key] = pygame.font.Font(path, size)
        return self.fonts[key]

    @staticmethod
    def _mix(a, b, t):
        return tuple(max(0, min(255, int(round(a[i] * (1.0 - t) + b[i] * t)))) for i in range(3))

    @staticmethod
    def _initials(name):
        parts = [p for p in name.replace("-", " ").split() if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[1][0]).upper()
        return name[:2].upper()

    def _current_title(self, language):
        kind = self.page[0]
        if kind == "home":
            return "Moggle"
        if kind == "results":
            q = self.page[1].strip()
            return q if q else tr("results", language)
        if kind == "site":
            return SITES[self.page[1]].name
        return SITES[self.page[3]].name

    def _current_url(self):
        kind = self.page[0]
        if kind == "home":
            return "moggle://home"
        if kind == "results":
            return f"moggle://search?q={self.page[1]}" if self.page[1] else "moggle://search"
        if kind == "site":
            return f"https://{SITES[self.page[1]].domain}"
        return f"https://{SITES[self.page[3]].domain}/news/{self.page[2] + 1}"

    def _current_accent(self):
        kind = self.page[0]
        if kind == "site":
            return SITES[self.page[1]].color
        if kind == "article":
            return SITES[self.page[3]].color
        return self._ACCENT

    def _draw_back_icon(self, canvas, cx, cy, color):
        pygame.draw.line(canvas, color, (cx + 6, cy), (cx - 6, cy), 2)
        pygame.draw.line(canvas, color, (cx - 6, cy), (cx - 1, cy - 5), 2)
        pygame.draw.line(canvas, color, (cx - 6, cy), (cx - 1, cy + 5), 2)

    def _draw_home_icon(self, canvas, cx, cy, color):
        pts = [(cx - 7, cy - 1), (cx, cy - 7), (cx + 7, cy - 1)]
        pygame.draw.lines(canvas, color, False, pts, 2)
        pygame.draw.rect(canvas, color, (cx - 5, cy - 1, 10, 7), 2, border_radius=1)

    def _draw_search_icon(self, canvas, cx, cy, color):
        pygame.draw.circle(canvas, color, (cx - 2, cy - 2), 6, 2)
        pygame.draw.line(canvas, color, (cx + 3, cy + 3), (cx + 7, cy + 7), 2)

    def _draw_lock_icon(self, canvas, cx, cy, color):
        pygame.draw.rect(canvas, color, (cx - 5, cy - 1, 10, 7), 0, border_radius=2)
        pygame.draw.arc(canvas, color, (cx - 4, cy - 7, 8, 9), 0, 3.14159, 2)

    def _draw_close_icon(self, canvas, cx, cy, color):
        pygame.draw.line(canvas, color, (cx - 5, cy - 5), (cx + 5, cy + 5), 2)
        pygame.draw.line(canvas, color, (cx + 5, cy - 5), (cx - 5, cy + 5), 2)

    def _draw_chevron(self, canvas, cx, cy, color):
        pygame.draw.line(canvas, color, (cx - 3, cy - 5), (cx + 3, cy), 2)
        pygame.draw.line(canvas, color, (cx + 3, cy), (cx - 3, cy + 5), 2)

    def _draw_moggle_mark(self, canvas, x, y, size=14):
        colors = ((56, 189, 248), (129, 140, 248), (244, 114, 182), (52, 211, 153))
        r = max(3, size // 3)
        for i, color in enumerate(colors):
            cx = x + (i % 2) * (r * 2 + 2) + r
            cy = y + (i // 2) * (r * 2 + 2) + r
            pygame.draw.circle(canvas, color, (cx, cy), r)

    def _hovered(self, rect):
        return rect.collidepoint(self.hover_pos)

    def draw(self, screen, language, news, honor, respect, patrol_percent, weather=""):
        # Bucket hover state to avoid invalidating the cache on every pixel move.
        hover_idx = next((i for i, (r, _) in enumerate(self.links) if r.collidepoint(self.hover_pos)), -1)
        key = (screen.get_size(), language, self.page, self.query, self.editing,
               self.focus, hover_idx, self.scroll, tuple((e["kind"], e["day"]) for e in news.entries),
               news.peace_days, honor, respect, patrol_percent, weather)
        if key == self._render_key and self._rendered is not None:
            screen.blit(self._rendered, (0, 0))
            return

        w, h = self.SIZE
        canvas = pygame.Surface(self.SIZE)
        canvas.fill(self._BG_CANVAS)
        self.links = []
        t = lambda k: tr(k, language)
        accent = self._current_accent()

        # Subtle top ambient glow inside the viewport tinted by the active site color.
        glow = pygame.Surface((w, 240), pygame.SRCALPHA)
        for step in range(8):
            alpha = max(0, 18 - step * 2)
            radius_w = w - step * 90
            radius_h = 260 - step * 22
            pygame.draw.ellipse(
                glow,
                (*accent, alpha),
                ((w - radius_w) // 2, -135 + step * 8, radius_w, radius_h),
            )
        canvas.blit(glow, (0, 126))

        def text(value, x, y, size=18, color=None, bold=False):
            surf = self._font(size, bold=bold).render(str(value), True, color or self._TEXT)
            canvas.blit(surf, (x, y))
            return surf

        def text_clipped(value, x, y, max_w, size=18, color=None, bold=False):
            value = str(value)
            font = self._font(size, bold=bold)
            if font.size(value)[0] > max_w:
                while value and font.size(value + "…")[0] > max_w:
                    value = value[:-1]
                value = value.rstrip() + "…"
            return text(value, x, y, size, color, bold=bold)

        def register_link(rect, action, radius=10):
            idx = len(self.links)
            if self.focus == idx:
                pygame.draw.rect(canvas, self._FOCUS, rect.inflate(4, 4), 2, border_radius=radius + 2)
            self.links.append((rect, action))
            return idx

        def button_pill(label, rect, action, fill=None, hover_fill=None, text_color=None, size=15, radius=None):
            rect = pygame.Rect(rect)
            radius = rect.height // 2 if radius is None else radius
            is_hover = self._hovered(rect)
            bg = (hover_fill or self._BG_PILL_HOVER) if is_hover else (fill or self._BG_PILL)
            pygame.draw.rect(canvas, bg, rect, border_radius=radius)
            pygame.draw.rect(canvas, self._BORDER_LIGHT if is_hover else self._BORDER, rect, 1, border_radius=radius)
            surf = self._font(size).render(str(label), True, text_color or self._TEXT)
            canvas.blit(surf, surf.get_rect(center=rect.center))
            register_link(rect, action, radius)

        def paragraph(value, x, y, width, size=19, color=None):
            color = color or self._TEXT_MUTED
            font = self._font(size)
            line = ""
            for word in value.split():
                trial = f"{line} {word}".strip()
                if line and font.size(trial)[0] > width:
                    text(line, x, y, size, color)
                    y += size + 10
                    line = word
                else:
                    line = trial
            if line:
                text(line, x, y, size, color)
                y += size + 10
            return y

        # ── 1. Top Tab Strip (44px) ─────────────────────────────────────────
        pygame.draw.rect(canvas, self._BG_CHROME, (0, 0, w, 44))
        # Subtle decorative window dots (far left)
        for i, dot_col in enumerate(((239, 68, 68), (245, 158, 11), (16, 185, 129))):
            pygame.draw.circle(canvas, self._mix(self._BG_CHROME, dot_col, 0.72), (24 + i * 18, 22), 5)

        # Active rounded browser tab seamlessly merging into toolbar
        tab_rect = pygame.Rect(88, 8, 270, 36)
        pygame.draw.rect(canvas, self._BG_TOOLBAR, tab_rect, border_top_left_radius=12, border_top_right_radius=12)
        pygame.draw.circle(canvas, accent, (tab_rect.x + 20, tab_rect.centery), 6)
        text_clipped(self._current_title(language), tab_rect.x + 36, tab_rect.y + 9, 195, 15, self._TEXT)
        # Tab close button
        tab_close = pygame.Rect(w - 50, 8, 34, 28)
        if self._hovered(tab_close):
            pygame.draw.rect(canvas, (190, 48, 56), tab_close, border_radius=8)
        self._draw_close_icon(canvas, tab_close.centerx, tab_close.centery, self._TEXT if self._hovered(tab_close) else self._TEXT_MUTED)
        register_link(tab_close, ("close",), 8)

        # ── 2. Navigation Toolbar + Floating Pill Omnibox (52px) ───────────
        pygame.draw.rect(canvas, self._BG_TOOLBAR, (0, 44, w, 52))
        back_rect = pygame.Rect(20, 52, 36, 36)
        home_rect = pygame.Rect(62, 52, 36, 36)
        for r, icon_fn, act in (
            (back_rect, self._draw_back_icon, ("back",)),
            (home_rect, self._draw_home_icon, ("home",)),
        ):
            hov = self._hovered(r)
            if hov:
                pygame.draw.rect(canvas, self._BG_PILL_HOVER, r, border_radius=18)
            icon_fn(canvas, r.centerx, r.centery, self._TEXT if hov else self._TEXT_MUTED)
            register_link(r, act, 18)

        # Omnibox pill
        omni = pygame.Rect(114, 51, w - 256, 38)
        pygame.draw.rect(canvas, self._BG_OMNIBOX, omni, border_radius=19)
        border_col = self._ACCENT if self.editing else (self._BORDER_LIGHT if self._hovered(omni) else self._BORDER)
        pygame.draw.rect(canvas, border_col, omni, 2 if self.editing else 1, border_radius=19)
        if self.editing:
            self._draw_search_icon(canvas, omni.x + 22, omni.centery, self._ACCENT)
        else:
            self._draw_lock_icon(canvas, omni.x + 22, omni.centery + 1, (52, 211, 153) if self.page[0] in ("site", "article") else self._TEXT_DIM)

        display_url = self.query if (self.editing or self.query) else (self._current_url() if self.page[0] != "home" else t("placeholder"))
        url_color = self._TEXT if (self.editing or self.query or self.page[0] != "home") else self._TEXT_DIM
        shown = display_url
        max_url_w = omni.width - 140
        while shown and self._font(15).size(shown)[0] > max_url_w:
            shown = shown[1:]
        caret = "|" if self.editing else ""
        text(shown + caret, omni.x + 42, omni.y + 9, 15, url_color)
        register_link(omni, ("edit",), 19)

        # Primary Search pill button inside right edge of omnibox
        search_btn = pygame.Rect(omni.right - 104, omni.y + 4, 99, 30)
        button_pill(
            t("search"), search_btn, ("search",),
            fill=(29, 118, 178), hover_fill=(44, 142, 208),
            text_color=(255, 255, 255), size=14, radius=15,
        )

        # Right-side Close pill button
        close_btn = pygame.Rect(w - 126, 52, 106, 36)
        button_pill(t("close"), close_btn, ("close",), size=14)

        # ── 3. Slim Bookmarks Bar (30px) ────────────────────────────────────
        pygame.draw.rect(canvas, self._BG_TOOLBAR, (0, 96, w, 30))
        bx = 22
        for sid in self._BOOKMARK_IDS:
            s = SITES[sid]
            label_w = self._font(13).size(s.name)[0]
            chip = pygame.Rect(bx, 99, label_w + 30, 22)
            if chip.right > w - 22:
                break
            hov = self._hovered(chip)
            active = self.page[0] == "site" and self.page[1] == sid
            if hov or active:
                pygame.draw.rect(canvas, self._BG_PILL_HOVER if hov else self._BG_PILL, chip, border_radius=11)
            pygame.draw.circle(canvas, s.color, (chip.x + 11, chip.centery), 4)
            text(s.name, chip.x + 21, chip.y + 3, 13, self._TEXT if (hov or active) else self._TEXT_MUTED)
            register_link(chip, ("site", sid), 11)
            bx = chip.right + 10
        pygame.draw.line(canvas, self._BORDER, (0, 126), (w, 126), 1)

        # ── 4. Main Scrollable Viewport ─────────────────────────────────────
        body = pygame.Rect(0, 127, w, h - 127 - 32)
        canvas.set_clip(body)
        pad_x = 56
        content_w = w - pad_x * 2
        y = body.top + 28 - self.scroll
        kind = self.page[0]

        if kind in ("home", "results"):
            if kind == "home":
                # Modern hero header sized so all 10 site cards fit above the fold.
                self._draw_moggle_mark(canvas, pad_x, y + 6, 18)
                text("Moggle", pad_x + 28, y - 2, 28, self._TEXT, bold=True)
                text_clipped(t("welcome"), pad_x, y + 36, content_w, 15, self._TEXT_MUTED)
                y += 66
                text(t("sites"), pad_x, y, 17, self._TEXT, bold=True)
                y += 29
            else:
                ids = search_sites(self.page[1], language)
                title_str = f'{t("results")} — “{self.page[1]}”' if self.page[1] else t("results")
                t_surf = text_clipped(title_str, pad_x, y, content_w - 80, 24, self._TEXT, bold=True)
                count_rect = pygame.Rect(pad_x + t_surf.get_width() + 12, y + 4, 36, 22)
                pygame.draw.rect(canvas, self._ACCENT_SOFT, count_rect, border_radius=11)
                cnt = self._font(13, bold=True).render(str(len(ids)), True, self._ACCENT)
                canvas.blit(cnt, cnt.get_rect(center=count_rect.center))
                y += 44

            ids = list(range(len(SITES))) if kind == "home" else search_sites(self.page[1], language)
            if not ids:
                empty_card = pygame.Rect(pad_x, y, content_w, 96)
                pygame.draw.rect(canvas, self._BG_CARD, empty_card, border_radius=14)
                pygame.draw.rect(canvas, self._BORDER, empty_card, 1, border_radius=14)
                text(t("empty"), empty_card.x + 28, empty_card.y + 34, 19, self._TEXT_MUTED)
                content_height = 170
            else:
                gap = 14
                card_w = (content_w - gap) // 2
                card_h = 74
                for n, i in enumerate(ids):
                    site = SITES[i]
                    x = pad_x + (n % 2) * (card_w + gap)
                    cy = y + (n // 2) * (card_h + gap)
                    rect = pygame.Rect(x, cy, card_w, card_h)
                    if rect.bottom <= body.top or rect.top >= body.bottom:
                        continue
                    hov = self._hovered(rect)
                    pygame.draw.rect(canvas, self._BG_CARD_HOVER if hov else self._BG_CARD, rect, border_radius=14)
                    border = self._mix(self._BORDER, site.color, 0.65) if hov else self._BORDER
                    pygame.draw.rect(canvas, border, rect, 1, border_radius=14)

                    # Circular monogram favicon badge
                    icon_cx, icon_cy = x + 36, cy + card_h // 2
                    pygame.draw.circle(canvas, self._mix(self._BG_CARD, site.color, 0.25), (icon_cx, icon_cy), 20)
                    pygame.draw.circle(canvas, site.color, (icon_cx, icon_cy), 20, 2)
                    ini = self._font(14, bold=True).render(self._initials(site.name), True, self._TEXT)
                    canvas.blit(ini, ini.get_rect(center=(icon_cx, icon_cy)))

                    text_clipped(site.name, x + 70, cy + 12, card_w - 104, 17, self._TEXT, bold=True)
                    text_clipped(site.domain, x + 70, cy + 33, card_w - 104, 12, self._mix(self._TEXT_MUTED, site.color, 0.35))
                    text_clipped(t(site.description), x + 70, cy + 50, card_w - 104, 12, self._TEXT_DIM)
                    if hov:
                        self._draw_chevron(canvas, rect.right - 22, rect.centery, self._TEXT_MUTED)
                    register_link(rect.clip(body), ("site", i), 14)

                rows = (len(ids) + 1) // 2
                content_height = (y + self.scroll - body.top) + rows * (card_h + gap) + 16

        elif kind == "site":
            i = self.page[1]
            site = SITES[i]
            # Modern hero banner card
            hero = pygame.Rect(pad_x, y, content_w, 124)
            pygame.draw.rect(canvas, self._mix(self._BG_CARD, site.color, 0.14), hero, border_radius=16)
            pygame.draw.rect(canvas, self._mix(self._BORDER, site.color, 0.4), hero, 1, border_radius=16)
            # Large rounded icon badge
            badge = pygame.Rect(hero.x + 26, hero.y + 28, 68, 68)
            pygame.draw.rect(canvas, site.color, badge, border_radius=18)
            ini = self._font(26).render(self._initials(site.name), True, (255, 255, 255))
            canvas.blit(ini, ini.get_rect(center=badge.center))

            text(site.name, hero.x + 114, hero.y + 24, 30, self._TEXT, bold=True)
            dom_w = self._font(13).size(site.domain)[0] + 22
            dom_pill = pygame.Rect(hero.x + 114, hero.y + 66, dom_w, 24)
            pygame.draw.rect(canvas, self._BG_OMNIBOX, dom_pill, border_radius=12)
            text(site.domain, dom_pill.x + 11, dom_pill.y + 4, 13, self._mix(self._TEXT, site.color, 0.45))
            text_clipped(t(site.description), hero.x + 114 + dom_w + 14, hero.y + 69, hero.width - 140 - dom_w, 15, self._TEXT_MUTED)
            y += 146

            if i in (0, 1):
                entries = news.entries if i == 0 else [e for e in news.entries if e["kind"] == "crime"]
                if i == 1:
                    # Modern KPI metric cards side by side
                    stat_w = (content_w - 18) // 2
                    for col, (lbl, val, accent_col) in enumerate((
                        (t("patrols"), f"{patrol_percent}%", (56, 189, 248)),
                        (t("peace"), str(news.peace_days), (16, 185, 129)),
                    )):
                        sc = pygame.Rect(pad_x + col * (stat_w + 18), y, stat_w, 86)
                        pygame.draw.rect(canvas, self._BG_CARD, sc, border_radius=14)
                        pygame.draw.rect(canvas, self._BORDER, sc, 1, border_radius=14)
                        text(lbl, sc.x + 22, sc.y + 16, 14, self._TEXT_MUTED)
                        text(val, sc.x + 22, sc.y + 40, 28, accent_col, bold=True)
                    y += 108

                if not entries:
                    empty_card = pygame.Rect(pad_x, y, content_w, 84)
                    pygame.draw.rect(canvas, self._BG_CARD, empty_card, border_radius=14)
                    pygame.draw.rect(canvas, self._BORDER, empty_card, 1, border_radius=14)
                    text(t("no_news"), empty_card.x + 24, empty_card.y + 30, 17, self._TEXT_MUTED)
                    y += 96
                for entry in entries:
                    ec = pygame.Rect(pad_x, y, content_w, 60)
                    if ec.bottom > body.top and ec.top < body.bottom:
                        hov = self._hovered(ec)
                        cat_col = self._CATEGORY_COLORS.get(entry["kind"], self._ACCENT)
                        pygame.draw.rect(canvas, self._BG_CARD_HOVER if hov else self._BG_CARD, ec, border_radius=12)
                        pygame.draw.rect(canvas, self._mix(self._BORDER, cat_col, 0.55) if hov else self._BORDER, ec, 1, border_radius=12)
                        day_label = f'{t("day")} {entry["day"] + 1}'
                        dw = self._font(13).size(day_label)[0] + 20
                        dp = pygame.Rect(ec.x + 18, ec.centery - 13, dw, 26)
                        pygame.draw.rect(canvas, self._mix(self._BG_CARD, cat_col, 0.22), dp, border_radius=13)
                        text(day_label, dp.x + 10, dp.y + 5, 13, cat_col)
                        text_clipped(t(entry["kind"]), dp.right + 16, ec.centery - 11, ec.width - dw - 84, 18, self._TEXT)
                        self._draw_chevron(canvas, ec.right - 24, ec.centery, self._TEXT if hov else self._TEXT_DIM)
                        register_link(ec.clip(body), ("article", entry["kind"], entry["day"], i), 12)
                    y += 72
            else:
                # Info card
                info_card = pygame.Rect(pad_x, y, content_w, 96)
                pygame.draw.rect(canvas, self._BG_CARD, info_card, border_radius=14)
                pygame.draw.rect(canvas, self._BORDER, info_card, 1, border_radius=14)
                paragraph(t(INFO_KEYS[i]), info_card.x + 26, info_card.y + 24, info_card.width - 52, 18, self._TEXT)
                y += 116

                if i == 3:
                    stat_w = (content_w - 18) // 2
                    for col, (lbl, val, accent_col) in enumerate((
                        (t("honor_label"), f"{honor:.0f}", (16, 185, 129)),
                        (t("respect"), f"{respect:.0f}", (56, 189, 248)),
                    )):
                        sc = pygame.Rect(pad_x + col * (stat_w + 18), y, stat_w, 86)
                        pygame.draw.rect(canvas, self._BG_CARD, sc, border_radius=14)
                        pygame.draw.rect(canvas, self._BORDER, sc, 1, border_radius=14)
                        text(lbl, sc.x + 22, sc.y + 16, 14, self._TEXT_MUTED)
                        text(val, sc.x + 22, sc.y + 40, 28, accent_col, bold=True)
                    y += 108

                if i == 6 and weather:
                    wc = pygame.Rect(pad_x, y, content_w, 78)
                    pygame.draw.rect(canvas, self._mix(self._BG_CARD, site.color, 0.14), wc, border_radius=14)
                    pygame.draw.rect(canvas, self._BORDER, wc, 1, border_radius=14)
                    text(weather, wc.x + 24, wc.y + 25, 22, self._TEXT)
                    y += 96

                if i == 9:
                    button_pill("Vyshneve News  →", (pad_x, y + 6, 220, 42), ("site", 0),
                                fill=self._ACCENT_SOFT, hover_fill=(38, 70, 100), size=15)
                    y += 64

            content_height = y + self.scroll - body.top + 32

        else:
            # Modern editorial article reader card with dynamic height
            _, article_kind, day, source = self.page
            src = SITES[source]
            cat_col = self._CATEGORY_COLORS.get(article_kind, self._ACCENT)
            article_w = min(content_w, 860)
            ax = (w - article_w) // 2
            text_w = article_w - 80

            def wrap_lines(value, size, bold=False):
                font = self._font(size, bold=bold)
                lines = []
                line = ""
                for word in value.split():
                    trial = f"{line} {word}".strip()
                    if line and font.size(trial)[0] > text_w:
                        lines.append(line)
                        line = word
                    else:
                        line = trial
                if line:
                    lines.append(line)
                return lines

            title_lines = wrap_lines(t(article_kind), 26, bold=True)
            body_lines = wrap_lines(t(article_kind + "_body"), 17)
            card_h = 34 + 48 + len(title_lines) * 36 + 32 + len(body_lines) * 28 + 28 + 38 + 36
            card = pygame.Rect(ax, y, article_w, card_h)
            pygame.draw.rect(canvas, self._BG_CARD, card, border_radius=16)
            pygame.draw.rect(canvas, self._BORDER, card, 1, border_radius=16)

            ay = card.y + 34
            # Source pill + day pill
            sw = self._font(13, bold=True).size(src.name)[0] + 34
            sp = pygame.Rect(ax + 40, ay, sw, 26)
            pygame.draw.rect(canvas, self._mix(self._BG_CARD, src.color, 0.2), sp, border_radius=13)
            pygame.draw.circle(canvas, src.color, (sp.x + 13, sp.centery), 5)
            text(src.name, sp.x + 24, sp.y + 5, 13, self._TEXT, bold=True)

            day_label = f'{t("day")} {day + 1}'
            dw = self._font(13, bold=True).size(day_label)[0] + 22
            dp = pygame.Rect(sp.right + 10, ay, dw, 26)
            pygame.draw.rect(canvas, self._mix(self._BG_CARD, cat_col, 0.18), dp, border_radius=13)
            text(day_label, dp.x + 11, dp.y + 5, 13, cat_col, bold=True)
            ay += 48

            for line in title_lines:
                text(line, ax + 40, ay, 26, self._TEXT, bold=True)
                ay += 36
            pygame.draw.line(canvas, self._BORDER, (ax + 40, ay + 10), (ax + article_w - 40, ay + 10), 1)
            ay += 32
            for line in body_lines:
                text(line, ax + 40, ay, 17, self._TEXT_MUTED)
                ay += 28
            button_pill(f"←  {t('back')}", (ax + 40, ay + 24, 150, 38), ("back",), size=14)
            content_height = max(card.height + 56, ay + 90 + self.scroll - body.top)

        canvas.set_clip(None)
        self.max_scroll = max(0, content_height - body.height)

        # Subtle modern scrollbar thumb when scrollable
        if self.max_scroll > 0:
            track = pygame.Rect(w - 10, body.top + 8, 5, body.height - 16)
            thumb_h = max(32, int(track.height * body.height / (body.height + self.max_scroll)))
            thumb_y = track.y + int((track.height - thumb_h) * (self.scroll / self.max_scroll))
            pygame.draw.rect(canvas, (72, 82, 106), (track.x, thumb_y, track.width, thumb_h), border_radius=3)

        # ── 5. Minimal Bottom Status Bar (32px) ─────────────────────────────
        pygame.draw.rect(canvas, self._BG_CHROME, (0, h - 32, w, 32))
        pygame.draw.line(canvas, self._BORDER, (0, h - 32), (w, h - 32), 1)
        text(t("hint"), 24, h - 23, 13, self._TEXT_DIM)

        self._rendered = pygame.transform.smoothscale(canvas, screen.get_size())
        self._render_key = key
        screen.blit(self._rendered, (0, 0))

    def _activate(self, action):
        if action[0] == "close":
            self.close()
        elif action[0] == "back":
            self.back()
        elif action[0] == "edit":
            self.editing = True
            self.selected_all = False
        elif action[0] == "search":
            self.search()
        else:
            self.go(action)

    def handle_event(self, event, screen_size):
        if not self.open:
            return False
        if event.type == pygame.MOUSEMOTION:
            self.hover_pos = (
                event.pos[0] * self.SIZE[0] / max(1, screen_size[0]),
                event.pos[1] * self.SIZE[1] / max(1, screen_size[1]),
            )
            return True
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.close()
            elif self.editing:
                if event.key == pygame.K_RETURN or event.key == pygame.K_KP_ENTER:
                    self.search()
                elif event.key == pygame.K_a and event.mod & pygame.KMOD_CTRL:
                    self.selected_all = True
                elif event.key == pygame.K_BACKSPACE:
                    self.query = "" if self.selected_all else self.query[:-1]
                    self.selected_all = False
                elif event.key == pygame.K_TAB:
                    self.editing = False
            elif event.key == pygame.K_BACKSPACE:
                self.back()
            elif event.key == pygame.K_TAB and self.links:
                self.focus = (self.focus + 1) % len(self.links)
            elif event.key in (pygame.K_UP, pygame.K_PAGEUP):
                self.scroll = max(0, self.scroll - 55)
            elif event.key in (pygame.K_DOWN, pygame.K_PAGEDOWN):
                self.scroll = min(getattr(self, "max_scroll", 0), self.scroll + 55)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and 0 <= self.focus < len(self.links):
                self._activate(self.links[self.focus][1])
        elif event.type == pygame.TEXTINPUT and self.editing:
            self.query = (("" if self.selected_all else self.query) + event.text)[:100]
            self.selected_all = False
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            x = event.pos[0] * self.SIZE[0] / max(1, screen_size[0])
            y = event.pos[1] * self.SIZE[1] / max(1, screen_size[1])
            self.hover_pos = (x, y)
            for rect, action in self.links:
                if rect.collidepoint(x, y):
                    self._activate(action)
                    break
            else:
                self.editing = False
        elif event.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, min(getattr(self, "max_scroll", 0), self.scroll - event.y * 55))
        return True
