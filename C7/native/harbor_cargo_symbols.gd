extends RefCounted
## Original small inventory illustrations for installations without a resource sheet.
## The surrounding frame, art scale and optional campaign art are owned by the tray.

static func drawing(good: String) -> String:
    var body := ""
    match good.to_lower():
        "furs", "fur":
            body = """<path fill="#975f36" d="m23 8 7 3 6-4 5 5 10 1-3 8 5 10-5 5 2 9-9-3-7 6-5-7-10 1 4-10-6-4 6-8z"/>
            <path fill="#c59b67" d="m29 15 6-3 6 5-1 8 5 11-7-2-4 6-4-7-5 2 5-13z"/>
            <path fill="none" stroke="#ebc795" d="m31 24 2-7m1 14 2-9m4 8-2-8"/>"""
        "silks", "silk":
            body = """<path fill="#6767ab" d="m13 26 31-14 15 8-31 16-14-2z"/>
            <path fill="#b490c7" d="M17 23 43 9q3-1 7 4l3 5-26 14q-7 3-10-3z"/>
            <path fill="#e1af68" d="m30 16 6-3 8 9-6 3z"/>
            <path fill="#9c64a2" d="m20 33 29-14 7 7-25 16-10-1z"/>
            <path fill="#e0b4dc" d="M21 33q-5 1-3 7 3 7 10 6 7 0 7-4l-3-4q-5-4-7 0 0 3 3 3"/>
            <path fill="none" stroke="#ebc796" d="m46 24 4 5m-8-3 5 5"/>"""
        "dyes", "dye":
            body = """<path fill="#956d46" d="M14 24q9-8 22-1l-3 8 2 10q-4 5-16 4l-5-4 3-9z"/>
            <ellipse fill="#c44c5a" cx="25" cy="24" rx="10" ry="3"/>
            <path fill="#767c9e" d="m35 18 2-6 13-1 2 7-3 5q12 11 7 17-8 7-23 0-5-7 9-18z"/>
            <path fill="#465188" d="M36 29q9 6 18-1l2 9q-8 7-21 1z"/>
            <path fill="#baa376" d="m36 13 1-4 14 1-1 4z"/>
            <path fill="none" stroke="#e1c4bf" d="m19 32 2 8m16-9 4-5"/>"""
        "spices", "spice":
            body = """<path fill="#b29461" d="m22 13 4-5 10 3 8-2-2 8-4 4q16 12 13 21-7 7-32 2-8-8 10-23z"/>
            <path fill="#e4bf7e" d="m26 17 13 2-2 4-12-3z"/>
            <path fill="none" stroke="#8f623b" d="m29 25-6 9m11-8 4 14"/>
            <path fill="#ae432a" d="M36 38q13-9 17-9l2 3q-6 11-20 11zM24 43q12-8 16-6-5 8-15 9z"/>
            <path fill="none" stroke="#97ad70" d="m52 29 1-5m-14 13 4-3"/>"""
        "incense":
            body = """<path fill="none" stroke="#c5ada2" d="M29 24c-10-7 11-7 3-16m8 16c10-8-7-9 1-17"/>
            <path fill="#a16b3a" d="m17 29 36-2-7 11-16 4-10-6z"/>
            <ellipse fill="#d0a15b" cx="35" cy="28" rx="18" ry="5"/>
            <ellipse fill="#74442b" cx="35" cy="27" rx="12" ry="2.7"/>
            <path fill="#efb25e" d="m24 27 5-4 6 3 5-4 5 5z"/>
            <path fill="#d3a25c" d="m31 39 10-1-2 5 7 2-1 2-21-1 1-2 6-1z"/>
            <path fill="none" stroke="#edc588" d="m22 32 8 4"/>"""
        "gems", "gem":
            body = """<path fill="#418c82" d="m12 30 7-9 11 1 6 8-15 12z"/>
            <path fill="#90ddd0" d="m13 30 7-8 4 8-4 10z"/>
            <path fill="#b55a69" d="m31 26 8-13 13 1 8 10-17 19z"/>
            <path fill="#ec98a2" d="m33 25 7-11 5 10-3 16z"/>
            <path fill="#d77b89" d="m46 23 6-8 6 9z"/>
            <path fill="none" stroke="#f6ccc5" d="m48 9 2-5m7 8 5-2"/>"""
        "ivory":
            body = """<path fill="#d1bb89" d="M15 39q19 1 32-19l7-12q-1 23-22 35-10 6-16 3z"/>
            <path fill="#f3e5b7" d="M14 30q17 4 28-10l7-11q0 17-18 29-10 5-16 2z"/>
            <ellipse fill="#9d764c" cx="15" cy="35" rx="3.5" ry="5.6"/>
            <path fill="none" stroke="#faf2d3" d="M22 35q13-2 20-12"/>"""
        "saltpeter", "saltpetre":
            body = """<path fill="#989a83" d="m13 39 8-11 11 4 10-17 9 5 7 20-23 6z"/>
            <path fill="#e9e5c4" d="m23 35 1-14 6-5 5 5-3 18zm12-3 5-19 6-5 5 8-9 23z"/>
            <path fill="#c3d1c5" d="m44 38 7-11 7 1-2 10-12 4z"/>
            <path fill="none" stroke="#faf2d3" d="m26 33 2-11m12 8 6-15"/>"""
        "coal":
            body = """<path fill="#454b51" d="m12 34 9-11 13-1 6 9-9 12-15 1z"/>
            <path fill="#343a44" d="m27 27 9-16 13-2 9 9-5 14-13 7z"/>
            <path fill="#65717a" d="m30 25 8-12 10-2-4 10z"/>
            <path fill="#4a5359" d="m32 40 12-12 11 2 5 9-10 6-13 1z"/>
            <path fill="none" stroke="#92a0a4" d="m16 33 6-6 5-1m16 9 6-5"/>"""
        "oil":
            body = """<path fill="#394644" d="M20 14q15-8 29 0l1 27q-11 8-29 1z"/>
            <ellipse fill="#67726b" cx="35" cy="14" rx="14" ry="5"/>
            <path fill="none" stroke="#ad9e74" d="M20 20q16 7 30 0M21 35q14 6 29 0"/>
            <path fill="#cfa54e" d="M35 21q-12 13-3 15 13 3 3-15z"/>"""
        "rubber":
            body = """<path fill="#5c655c" d="M23 44C5 32 28 5 45 10s16 25-1 34q-11 6-21 0zm6-9c6 7 19-4 20-12 1-9-9-7-15-1s-8 11-5 13z" fill-rule="evenodd"/>
            <path fill="none" stroke="#a8ad93" d="M18 31q9-21 27-19m-24 26 3 3m24-1 5-6"/>
            <path fill="none" stroke="#303935" d="m24 20 4 2m4-10 4 3m11-3 2 4m5 5-5 1"/>"""
        "aluminum", "aluminium":
            body = """<path fill="#a1b4be" d="m12 31 26-12 15 7-26 14-14-3z"/>
            <path fill="#748a9a" d="m27 40 26-14 1 7-25 13z"/>
            <path fill="#c6d5d7" d="m22 21 24-12 11 4-25 14-11-3z"/>
            <path fill="#90a5b2" d="m33 27 24-14 2 8-26 13-12-4 1-6z"/>
            <path fill="none" stroke="#f1e9d8" d="m26 21 19-9"/>"""
        "uranium":
            body = """<path fill="#535c46" d="m14 36 8-13 9 2 7-13 14 4 7 19-10 9-23 2z"/>
            <path fill="#809458" d="m23 26 9 2 4-10 5-4-1 13-9 7z"/>
            <path fill="#a5bd69" d="m39 34 5-13 7-1-3 14-10 5z"/>
            <path fill="#becf84" d="m20 37 7-4 5 3-3 5-9 1z"/>
            <path fill="none" stroke="#e4e6a3" d="m43 31 2-7m-23 14 4-2"/>"""
    if body.is_empty():
        return ""
    return '<g stroke="#44382c" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round">' + body + '</g>'
