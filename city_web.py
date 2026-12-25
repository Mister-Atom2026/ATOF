"""Offline city websites and browser for the in-game phone."""
from dataclasses import dataclass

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
    """Full-screen, offline browser. All links stay inside the game."""
    SIZE = (960, 600)

    def __init__(self, font_path=None):
        self.font_path = str(font_path) if font_path else None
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
        self._render_key = None
        self._rendered = None

    def show(self):
        self.open = True
        self.page = ("home",)
        self.history = []
        self.query = ""
        self.editing = False
        self.selected_all = False
        self.scroll = 0
        self.focus = -1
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

    def _font(self, size):
        if size not in self.fonts:
            self.fonts[size] = pygame.font.Font(self.font_path, size)
        return self.fonts[size]

    def draw(self, screen, language, news, honor, respect, patrol_percent, weather=""):
        key = (screen.get_size(), language, self.page, self.query, self.editing,
               self.focus, self.scroll, tuple((e["kind"], e["day"]) for e in news.entries),
               news.peace_days, honor, respect, patrol_percent, weather)
        if key == self._render_key and self._rendered is not None:
            screen.blit(self._rendered, (0, 0))
            return
        canvas = pygame.Surface(self.SIZE)
        canvas.fill((15, 22, 35))
        self.links = []
        t = lambda key: tr(key, language)

        def text(value, x, y, size=20, color=(230, 237, 246)):
            canvas.blit(self._font(size).render(str(value), True, color), (x, y))

        def button(label, rect, page, color=(40, 55, 77)):
            rect = pygame.Rect(rect)
            idx = len(self.links)
            pygame.draw.rect(canvas, color, rect, border_radius=8)
            if self.focus == idx:
                pygame.draw.rect(canvas, (255, 202, 97), rect, 2, border_radius=8)
            text(label, rect.x + 12, rect.y + 8, 18)
            self.links.append((rect, page))

        def paragraph(value, x, y, width, size=20, color=(202, 215, 231)):
            font = self._font(size)
            line = ""
            for word in value.split():
                trial = f"{line} {word}".strip()
                if line and font.size(trial)[0] > width:
                    text(line, x, y, size, color)
                    y += size + 6
                    line = word
                else:
                    line = trial
            if line:
                text(line, x, y, size, color)
                y += size + 6
            return y

        pygame.draw.rect(canvas, (25, 36, 53), (0, 0, 960, 112))
        text("Moggle", 24, 15, 32, (106, 195, 255))
        button(t("back"), (190, 18, 105, 38), ("back",))
        button(t("home"), (304, 18, 110, 38), ("home",))
        button(t("close"), (828, 18, 110, 38), ("close",))
        search_rect = pygame.Rect(190, 65, 620, 36)
        pygame.draw.rect(canvas, (48, 65, 88), search_rect, border_radius=7)
        if self.editing:
            pygame.draw.rect(canvas, (106, 195, 255), search_rect, 2, border_radius=7)
        shown = self.query or t("placeholder")
        while shown and self._font(18).size(shown)[0] > 590:
            shown = shown[1:]
        text(shown + ("|" if self.editing else ""), 202, 72, 18)
        self.links.append((search_rect, ("edit",)))
        button(t("search"), (818, 65, 120, 36), ("search",), (34, 105, 157))

        # Clip and scroll the page body independently of the browser controls.
        body = pygame.Rect(0, 112, 960, 452)
        canvas.set_clip(body)
        y = 132 - self.scroll
        kind = self.page[0]
        if kind in ("home", "results"):
            text(t("sites") if kind == "home" else t("results"), 28, y, 26)
            y += 43
            ids = list(range(len(SITES))) if kind == "home" else search_sites(self.page[1], language)
            if not ids:
                text(t("empty"), 28, y, 20)
            for n, i in enumerate(ids):
                site = SITES[i]
                x = 28 + (n % 2) * 455
                cy = y + (n // 2) * 70
                rect = pygame.Rect(x, cy, 435, 60)
                if rect.bottom <= body.top or rect.top >= body.bottom:
                    continue
                pygame.draw.rect(canvas, (31, 44, 64), rect, border_radius=9)
                pygame.draw.rect(canvas, site.color, (x, cy, 7, 60), border_radius=3)
                text(site.name, x + 18, cy + 5, 20)
                text(t(site.description), x + 18, cy + 32, 15, (181, 200, 222))
                if self.focus == len(self.links):
                    pygame.draw.rect(canvas, (255, 202, 97), rect, 2, border_radius=9)
                self.links.append((rect.clip(body), ("site", i)))
            content_height = 70 + ((len(ids) + 1) // 2) * 70
        elif kind == "site":
            i = self.page[1]
            site = SITES[i]
            pygame.draw.rect(canvas, site.color, (28, y, 6, 45), border_radius=3)
            text(site.name, 48, y + 3, 30)
            text(site.domain, 48, y + 39, 14, (147, 175, 206))
            y += 68
            y = paragraph(t(site.description), 28, y, 870)
            y += 15
            if i in (0, 1):
                entries = news.entries if i == 0 else [e for e in news.entries if e["kind"] == "crime"]
                if i == 1:
                    y = paragraph(f'{t("patrols")}: {patrol_percent}%', 28, y, 870)
                    y = paragraph(f'{t("peace")}: {news.peace_days}', 28, y, 870)
                    y += 8
                if not entries:
                    y = paragraph(t("no_news"), 28, y, 870)
                for entry in entries:
                    label = f'{t("day")} {entry["day"] + 1} · {t(entry["kind"])}'
                    rect = pygame.Rect(28, y, 885, 40)
                    if rect.bottom > body.top and rect.top < body.bottom:
                        button(label, rect, ("article", entry["kind"], entry["day"], i))
                    y += 47
            else:
                y = paragraph(t(INFO_KEYS[i]), 28, y, 870)
                if i == 3:
                    y = paragraph(f'{t("honor_label")}: {honor:.0f}  ·  {t("respect")}: {respect:.0f}', 28, y, 870)
                if i == 6 and weather:
                    y = paragraph(weather, 28, y, 870)
                if i == 9:
                    button("Vyshneve News", (28, y + 10, 220, 40), ("site", 0))
                    y += 55
            content_height = y + self.scroll - 112 + 20
        else:
            _, article_kind, day, source = self.page
            text(SITES[source].name, 28, y, 18, (106, 195, 255))
            y += 34
            y = paragraph(t(article_kind), 28, y, 880, 28, (240, 244, 250))
            y = paragraph(f'{t("day")} {day + 1}', 28, y + 8, 880, 16)
            y = paragraph(t(article_kind + "_body"), 28, y + 16, 880)
            content_height = y + self.scroll - 112 + 20
        canvas.set_clip(None)
        self.max_scroll = max(0, content_height - body.height)
        pygame.draw.rect(canvas, (25, 36, 53), (0, 564, 960, 36))
        text(t("hint"), 28, 571, 16, (170, 190, 213))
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
            self.query = (( "" if self.selected_all else self.query) + event.text)[:100]
            self.selected_all = False
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            x = event.pos[0] * self.SIZE[0] / max(1, screen_size[0])
            y = event.pos[1] * self.SIZE[1] / max(1, screen_size[1])
            for rect, action in self.links:
                if rect.collidepoint(x, y):
                    self._activate(action)
                    break
            else:
                self.editing = False
        elif event.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, min(getattr(self, "max_scroll", 0), self.scroll - event.y * 55))
        return True
