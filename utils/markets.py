"""Turn a free-text target market into the country code that JSearch needs."""
import re

COUNTRIES = {
    "united states": "us", "united states of america": "us", "usa": "us", "us": "us", "u.s.": "us", "america": "us",
    "united kingdom": "gb", "uk": "gb", "great britain": "gb", "england": "gb", "scotland": "gb", "wales": "gb",
    "argentina": "ar", "australia": "au", "austria": "at", "bangladesh": "bd", "belgium": "be", "brazil": "br",
    "canada": "ca", "chile": "cl", "china": "cn", "colombia": "co", "czech republic": "cz", "czechia": "cz",
    "denmark": "dk", "egypt": "eg", "finland": "fi", "france": "fr", "germany": "de", "greece": "gr",
    "hong kong": "hk", "hungary": "hu", "india": "in", "indonesia": "id", "ireland": "ie", "israel": "il",
    "italy": "it", "japan": "jp", "kenya": "ke", "malaysia": "my", "mexico": "mx", "netherlands": "nl",
    "new zealand": "nz", "nigeria": "ng", "norway": "no", "pakistan": "pk", "philippines": "ph", "poland": "pl",
    "portugal": "pt", "romania": "ro", "saudi arabia": "sa", "singapore": "sg", "south africa": "za",
    "south korea": "kr", "spain": "es", "sri lanka": "lk", "sweden": "se", "switzerland": "ch", "taiwan": "tw",
    "thailand": "th", "turkey": "tr", "uae": "ae", "united arab emirates": "ae", "ukraine": "ua", "vietnam": "vn",
}
# Georgia is left out because it is also a country.
US_STATES = """alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|hawaii|idaho|illinois|
indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|
nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|
pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|
west virginia|wisconsin|wyoming""".replace("\n", "").split("|")
# Only abbreviations that are not also country codes (CA, IN and DE are ambiguous).
US_ABBREVIATIONS = "ak ct dc fl hi ia ks mi nd nh nj nm nv ny oh ok or ri tx ut vt wa wi wv wy".split()
COUNTRIES.update({name: "us" for name in US_STATES + US_ABBREVIATIONS})


def infer_country(market):
    """Return a country code, or None when the market is unclear."""
    parts = [part.strip().lower() for part in re.split(r"[,/()]", market or "") if part.strip()]
    return COUNTRIES.get(parts[-1]) if parts else None
