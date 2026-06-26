#!/usr/bin/env python3
"""
重建 static/reader/data/catalog.json 的分類字段。
在現有 catalog.json（只有 id/n/feat）上加 cat 字段，
然後供 index.html 渲染分類視圖。
"""
import json, unicodedata, re
from pathlib import Path

SRC = Path('static/reader/data/catalog.json')
data = json.load(open(SRC))

def fold(s):
    """IAST → ASCII 折疊，用於寬鬆匹配。"""
    s = unicodedata.normalize('NFD', s)
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    return s.lower()

# 按優先級排列，第一個命中的就是分類
RULES = [
    # 初學者（手工）
    ('beginner', lambda id_: id_ in ('Bhagavadgītā', 'Nala')),

    # 史詩
    ('epic', lambda id_: any(x in id_ for x in ('Mahābhārata', 'Rāmāyaṇa', 'Harivaṃśa'))),

    # 吠陀（含梵書、森林書、奧義書、祭典經書）
    ('vedic', lambda id_: any(x in fold(id_) for x in (
        'veda', 'brahman', 'aranyak', 'opanisad', 'opanisat',
        'samhita', 'srautasutra', 'grhyasutra', 'kausikasut',
        'vaitanasut', 'nirukta', 'pratisakha', 'jaiminiy',
        'gobhil', 'drahy', 'hiranyk', 'atharvapr', 'rgvidhana',
        'bindupanisa', 'bindupanisat',
    )) or any(x in id_ for x in (
        'Upaniṣad', 'Upaniṣat', 'Āraṇyaka', 'Brāhmaṇa', 'Saṃhitā',
        'śrautasūtra', 'gṛhyasūtra', 'Veda', 'upaniṣad', 'upaniṣat',
        'bindūpaniṣad', 'bindūpaniṣat',
    ))),

    # 往世書
    ('purana', lambda id_: 'Purāṇa' in id_ or 'purāṇa' in id_
               or id_ in ('Devīmāhātmya', 'Haribhaktivilāsa',
                           'Kṛṣṇāmṛtamahārṇava', 'Mukundamālā', 'Maṇimāhātmya')),

    # 佛教梵語
    ('buddhist', lambda id_: any(x in fold(id_) for x in (
        'abhidharma', 'paramita', 'bodhi', 'buddhacarit', 'avadana',
        'lalitavistara', 'nagarjun', 'bodhicarya', 'madhyamaka',
        'prasannapada', 'saundaranand', 'sanghabhed', 'vimsatika',
        'siksasamucc', 'vimalakirt', 'astasahasrika', 'lankavatara',
        'saddharmapund', 'samvitsiddh', 'mahavastuav',
    ))),

    # 詩歌與戲劇 (kāvya)
    ('kavya', lambda id_: any(x in fold(id_) for x in (
        'meghaduta', 'kumarasam', 'raghuva', 'kiratar', 'naisadha',
        'mrcchakatika', 'mudrarak', 'gitagovind', 'kadambar', 'harsacarit',
        'sisupalav', 'dasaku', 'natyasastr', 'kavyadar', 'kavyalank',
        'pancatantra', 'hitopadesa', 'kathasarit', 'simhasanadvat',
        'sukasapta', 'aryasapta', 'rtusamh', 'satakatraya',
        'bhallata', 'brhatkatha', 'bharataman', 'narmam',
        'astavakragit', 'haladut', 'hamsadut', 'hamsa sam', 'hamsasam',
        'kokilasam', 'caurapanc', 'smaradip', 'rasikap', 'rasikas',
        'bhramar', 'amavasataka', 'amarusataka', 'suryasataka',
        'kamasutra', 'gudh', 'abhinav.*cinta', 'commentary.*kavya',
        'bhadrabahucarit',
    )) or id_ in (
        'Kāmasūtra', 'Kāvyālaṃkāra', 'Kāvyālaṃkāravṛtti',
        'Commentary on the Kāvyālaṃkāravṛtti',
        'Haṃsadūta', 'Amaruśataka', 'Abhinavacintāmaṇi',
        'Gūḍhārthadīpikā', 'Tantrākhyāyikā',
    )),

    # 哲學（darśana）
    ('philosophy', lambda id_: any(x in fold(id_) for x in (
        'nyaya', 'vaisesika', 'vedantasara', 'vedantaparib', 'vivekacuda',
        'mimamsa', 'samkhya', 'yogasutra', 'tattvavaisa', 'rajamartand',
        'tarkasam', 'brahmasutra', 'tattvacinta', 'pancarthab',
        'sarvadar', 'padarthacandrik', 'padarthad',
        'sphutarth', 'janmam', 'pañcārth',
    )) or id_ in ('Gaṇakārikā', 'Sūryasiddhānta')),

    # 語法與詞典
    ('grammar', lambda id_: any(x in fold(id_) for x in (
        'astadhy', 'mahabhasy', 'kasikav', 'siddhantakau', 'vakyapad',
        'amarakos', 'amarakosa', 'namalin', 'nighant', 'trikand',
        'mugdhava', 'paramanan',
    )) or id_ in ('Abhidhānacintāmaṇi',) or 'Indu (ad' in id_),

    # 密教與瑜伽（Tantra / Śaiva / Śākta）
    ('tantra', lambda id_: any(x in fold(id_) for x in (
        'tantralok', 'tantrasara', 'tantramas', 'agamad', 'bhairava',
        'pasupat', 'goraksa', 'hathayoga', 'gheranda',
        'acintyastav', 'amaraugha', 'spandakarik', 'vatulana',
        'sivasutra', 'saktavijn', 'satvata', 'mahacina',
        'matrkab', 'mrgendra', 'rasahrdaya',
        'uddamares', 'todala', 'devikalott', 'garbhopanis',
    )) or id_ in ('Paraśurāmakalpasūtra', 'Śāktavijñāna', 'Tantrasāra',
                   'Devīkālottarāgama', 'Garbhopaniṣat', 'Sātvatatantra')),

    # 醫學與鍊金（Āyurveda / Rasaśāstra）
    ('ayurveda', lambda id_: any(x in fold(id_) for x in (
        'caraka', 'susruta', 'astanga', 'ayurveda', 'bhavaprak', 'dhanvant',
        'yogaratn', 'anandakanda', 'sarngadha', 'nibandhasam',
        'nadipariksa', 'sarvangasun', 'rasaratna', 'rasataran',
        'rasendrac', 'rasaprakas', 'rasasank', 'rasarno',
        'bijanigh', 'krsipara', 'dhanurveda', 'syainik',
        'agastiya', 'ratnadipi', 'ratnat',
    )) or re.search(r'^Ras(a|e|ā)', id_) is not None
        or id_.startswith('Agastīya')
        or 'rasayana' in fold(id_) or 'rasadhyay' in fold(id_)),

    # 法典（dharmaśāstra / smṛti）
    ('dharma', lambda id_: any(x in fold(id_) for x in (
        'dharmasutr', 'dharmasastr', 'arthasastr', 'kautil', 'grhastha',
    )) or any(x in id_ for x in (
        'smṛti', 'Smṛti', 'Smṛtiṭīkā',
        'Manusmṛti', 'Yājñavalkyasmṛti', 'Viṣṇusmṛti',
        'Āpastambadharmasūtra', 'Baudhāyanadharmasūtra',
        'Gautamadharmasūtra', 'Vasiṣṭhadharmasūtra',
        'Vaikhanasadharmasūtra',
    ))),
]

CAT_LABELS = {
    'beginner':   {'zh': '初學者推薦', 'en': 'Beginner', 'th': 'เริ่มต้น'},
    'epic':       {'zh': '史詩', 'en': 'Epic', 'th': 'มหากาพย์'},
    'vedic':      {'zh': '吠陀', 'en': 'Vedic', 'th': 'พระเวท'},
    'purana':     {'zh': '往世書', 'en': 'Purāṇas', 'th': 'ปุราณะ'},
    'buddhist':   {'zh': '佛教梵語', 'en': 'Buddhist Sanskrit', 'th': 'สันสกฤตพุทธ'},
    'kavya':      {'zh': '詩歌文學', 'en': 'Kāvya & Nāṭya', 'th': 'กาพย์'},
    'philosophy': {'zh': '哲學論書', 'en': 'Darśana', 'th': 'ปรัชญา'},
    'grammar':    {'zh': '語法詞典', 'en': 'Grammar & Lexicography', 'th': 'ไวยากรณ์'},
    'tantra':     {'zh': '密教瑜伽', 'en': 'Śaiva & Tantra', 'th': 'ตันตระ'},
    'ayurveda':   {'zh': '醫學鍊金', 'en': 'Āyurveda & Rasaśāstra', 'th': 'อายุรเวท'},
    'dharma':     {'zh': '法典', 'en': 'Dharmaśāstra', 'th': 'ธรรมศาสตร์'},
    'other':      {'zh': '其他', 'en': 'Other', 'th': 'อื่น ๆ'},
}

CAT_ORDER = ['beginner','epic','vedic','purana','buddhist','kavya',
             'philosophy','grammar','tantra','ayurveda','dharma','other']

def classify(id_):
    for cat, fn in RULES:
        try:
            if fn(id_):
                return cat
        except Exception:
            pass
    return 'other'

# 打標並統計
counts = {}
for entry in data:
    cat = classify(entry['id'])
    entry['cat'] = cat
    counts[cat] = counts.get(cat, 0) + 1

print('分類統計:')
for cat in CAT_ORDER:
    print(f'  {cat:12} {counts.get(cat, 0):3d}')
others = [e['id'] for e in data if e['cat'] == 'other']
if others:
    print(f'\n未分類({len(others)}):')
    for o in sorted(others): print(' ', o)

# 回寫 catalog.json
with open(SRC, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
print(f'\n已更新 {SRC}')

# 同時輸出供 index.html 用的 cat_labels.json
OUT = Path('static/reader/data/cat_labels.json')
with open(OUT, 'w', encoding='utf-8') as f:
    json.dump({'labels': CAT_LABELS, 'order': CAT_ORDER}, f, ensure_ascii=False, indent=1)
print(f'已寫 {OUT}')
