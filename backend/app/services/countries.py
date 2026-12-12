"""English country names (as YouTube Studio prints them) to ISO 3166-1 alpha-2 codes.
Unknown names map to "OTHER", the bucket the audience estimate uses too."""

_TABLE = """
AF Afghanistan|AL Albania|DZ Algeria|AS American Samoa|AD Andorra|AO Angola|AI Anguilla
AQ Antarctica|AG Antigua and Barbuda|AR Argentina|AM Armenia|AW Aruba|AU Australia|AT Austria
AZ Azerbaijan|BS Bahamas|BH Bahrain|BD Bangladesh|BB Barbados|BY Belarus|BE Belgium|BZ Belize
BJ Benin|BM Bermuda|BT Bhutan|BO Bolivia|BA Bosnia and Herzegovina|BW Botswana|BR Brazil
IO British Indian Ocean Territory|VG British Virgin Islands|BN Brunei|BG Bulgaria|BF Burkina Faso
BI Burundi|CV Cape Verde|KH Cambodia|CM Cameroon|CA Canada|BQ Caribbean Netherlands
KY Cayman Islands|CF Central African Republic|TD Chad|CL Chile|CN China|CX Christmas Island
CC Cocos (Keeling) Islands|CO Colombia|KM Comoros|CG Congo (Republic)|CD Congo (DRC)
CK Cook Islands|CR Costa Rica|CI Cote d'Ivoire|HR Croatia|CU Cuba|CW Curacao|CY Cyprus
CZ Czechia|DK Denmark|DJ Djibouti|DM Dominica|DO Dominican Republic|EC Ecuador|EG Egypt
SV El Salvador|GQ Equatorial Guinea|ER Eritrea|EE Estonia|SZ Eswatini|ET Ethiopia
FK Falkland Islands|FO Faroe Islands|FJ Fiji|FI Finland|FR France|GF French Guiana
PF French Polynesia|GA Gabon|GM Gambia|GE Georgia|DE Germany|GH Ghana|GI Gibraltar|GR Greece
GL Greenland|GD Grenada|GP Guadeloupe|GU Guam|GT Guatemala|GG Guernsey|GN Guinea
GW Guinea-Bissau|GY Guyana|HT Haiti|HN Honduras|HK Hong Kong|HU Hungary|IS Iceland|IN India
ID Indonesia|IR Iran|IQ Iraq|IE Ireland|IM Isle of Man|IL Israel|IT Italy|JM Jamaica|JP Japan
JE Jersey|JO Jordan|KZ Kazakhstan|KE Kenya|KI Kiribati|XK Kosovo|KW Kuwait|KG Kyrgyzstan
LA Laos|LV Latvia|LB Lebanon|LS Lesotho|LR Liberia|LY Libya|LI Liechtenstein|LT Lithuania
LU Luxembourg|MO Macao|MG Madagascar|MW Malawi|MY Malaysia|MV Maldives|ML Mali|MT Malta
MH Marshall Islands|MQ Martinique|MR Mauritania|MU Mauritius|YT Mayotte|MX Mexico
FM Micronesia|MD Moldova|MC Monaco|MN Mongolia|ME Montenegro|MS Montserrat|MA Morocco
MZ Mozambique|MM Myanmar (Burma)|NA Namibia|NR Nauru|NP Nepal|NL Netherlands|NC New Caledonia
NZ New Zealand|NI Nicaragua|NE Niger|NG Nigeria|NU Niue|NF Norfolk Island|KP North Korea
MK North Macedonia|MP Northern Mariana Islands|NO Norway|OM Oman|PK Pakistan|PW Palau
PS Palestine|PA Panama|PG Papua New Guinea|PY Paraguay|PE Peru|PH Philippines|PN Pitcairn Islands
PL Poland|PT Portugal|PR Puerto Rico|QA Qatar|RE Reunion|RO Romania|RU Russia|RW Rwanda
BL Saint Barthelemy|SH Saint Helena|KN Saint Kitts and Nevis|LC Saint Lucia|MF Saint Martin
PM Saint Pierre and Miquelon|VC Saint Vincent and the Grenadines|WS Samoa|SM San Marino
ST Sao Tome and Principe|SA Saudi Arabia|SN Senegal|RS Serbia|SC Seychelles|SL Sierra Leone
SG Singapore|SX Sint Maarten|SK Slovakia|SI Slovenia|SB Solomon Islands|SO Somalia
ZA South Africa|KR South Korea|SS South Sudan|ES Spain|LK Sri Lanka|SD Sudan|SR Suriname
SJ Svalbard and Jan Mayen|SE Sweden|CH Switzerland|SY Syria|TW Taiwan|TJ Tajikistan
TZ Tanzania|TH Thailand|TL Timor-Leste|TG Togo|TK Tokelau|TO Tonga|TT Trinidad and Tobago
TN Tunisia|TR Turkey|TM Turkmenistan|TC Turks and Caicos Islands|TV Tuvalu|UG Uganda
UA Ukraine|AE United Arab Emirates|GB United Kingdom|US United States|UY Uruguay|UZ Uzbekistan
VU Vanuatu|VA Vatican City|VE Venezuela|VN Vietnam|VI U.S. Virgin Islands|WF Wallis and Futuna
EH Western Sahara|YE Yemen|ZM Zambia|ZW Zimbabwe|AX Aland Islands|BV Bouvet Island
TF French Southern Territories|HM Heard Island and McDonald Islands|GS South Georgia
UM U.S. Outlying Islands
"""

_ALIASES = {
    "türkiye": "TR",
    "turkiye": "TR",
    "czech republic": "CZ",
    "swaziland": "SZ",
    "burma": "MM",
    "myanmar": "MM",
    "cabo verde": "CV",
    "ivory coast": "CI",
    "macedonia": "MK",
    "east timor": "TL",
    "democratic republic of the congo": "CD",
    "republic of the congo": "CG",
    "republic of moldova": "MD",
    "russian federation": "RU",
    "korea": "KR",
    "south korea": "KR",
    "republic of korea": "KR",
    "usa": "US",
    "uk": "GB",
    "great britain": "GB",
    "vietnam": "VN",
    "viet nam": "VN",
    "the gambia": "GM",
    "the bahamas": "BS",
    "brunei darussalam": "BN",
    "hong kong sar china": "HK",
    "macau": "MO",
    "holy see": "VA",
    "palestinian territories": "PS",
    "curaçao": "CW",
    "réunion": "RE",
    "côte d’ivoire": "CI",
}


def _fold(name: str) -> str:
    return " ".join(name.casefold().replace("&", "and").split())


def _build() -> dict[str, str]:
    names: dict[str, str] = {}
    for entry in _TABLE.replace("\n", "|").split("|"):
        entry = entry.strip()
        if entry:
            code, _, name = entry.partition(" ")
            names[_fold(name)] = code
    names.update({_fold(alias): code for alias, code in _ALIASES.items()})
    return names


_NAMES = _build()


def country_code(label: str) -> str:
    """The ISO-2 code for a Studio country label or a code; "OTHER" when it is unknown."""
    text = label.strip()
    if len(text) == 2 and text.isalpha():
        return text.upper()
    return _NAMES.get(_fold(text), "OTHER")
