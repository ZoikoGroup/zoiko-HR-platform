"""A CV whose e-mail, phone and city share one line, and whose job is on the "Experience:" line itself."""
from app.modules.hr import cv_parser as C

CV = """Nikhil Menon
nikhil.menon@fastmail.com | +91 98450 66666 | Bengaluru
Experience: Weaver at Sundar Mills, Jan 2020 - Dec 2025
Education: Diploma in Textile Technology, 2019"""


def test_the_city_is_read_without_the_rest_of_the_contact_line():
    assert C._extract_location(CV) == "Bengaluru"
    assert C._extract_location("Asha\nasha@x.com | Pune, Maharashtra | 98450") == "Pune, Maharashtra"


def test_the_job_on_the_experience_line_counts():
    assert C._extract_experience(CV) == (6, 0)


def test_an_education_line_is_not_experience():
    assert C._extract_experience("Education: Diploma, Jan 2016 - Dec 2018") == (None, None)
