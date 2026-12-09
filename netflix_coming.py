"""Upcoming dated titles from Netflix's official monthly Tudum calendar."""
import re
from datetime import date, timedelta
from html.parser import HTMLParser

SOURCE = 'https://www.netflix.com/tudum/articles/new-on-netflix'
MONTHS = ('January February March April May June July August September October November December').split()
IDS = ('netflix_sa_coming_movies', 'netflix_sa_coming_series')


def definitions():
    return [{'id': ident, 'name': 'Coming Soon · ' + label,
             'type': kind, 'group': 'Netflix Saudi', 'mode': 'netflix_coming'}
            for ident, label, kind in zip(IDS, ('Movies', 'TV Shows'), ('movie', 'series'))]


class CalendarParser(HTMLParser):
    def __init__(self, today):
        super().__init__(convert_charrefs=True)
        self.today = today
        self.heading = None
        self.parts = []
        self.year = None
        self.day = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag in ('h1', 'h2', 'h3'):
            self.heading = tag
            self.parts = []

    def handle_data(self, data):
        if self.heading:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag != self.heading:
            return
        value = ' '.join(''.join(self.parts).split())
        self.heading = None
        if tag == 'h1':
            match = re.fullmatch(r'New on Netflix in ([A-Za-z]+) (20\d{2})', value, re.I)
            if match and match[1].title() in MONTHS:
                self.year = int(match[2])
        elif tag == 'h2':
            self.day = None
            match = re.fullmatch(r'([A-Za-z]+) (\d{1,2})', value)
            if match and match[1] in MONTHS and self.year:
                try:
                    self.day = date(self.year, MONTHS.index(match[1]) + 1, int(match[2]))
                except ValueError:
                    pass
        elif tag == 'h3' and self.day and self.today < self.day <= self.today + timedelta(days=90):
            if value and value.casefold() != 'coming soon':
                self.rows.append((self.day, value))


def parse_calendar(html, today):
    parser = CalendarParser(today)
    parser.feed(html)
    parser.close()
    return sorted(dict.fromkeys(parser.rows), key=lambda row: row[0])
