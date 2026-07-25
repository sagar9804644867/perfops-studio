"""Visual identity. One file, so rebranding is a five-minute job."""

COLORS = {
    "primary": "#2f6feb", "accent": "#e8590c", "ok": "#2f9e44",
    "warn": "#f08c00", "bad": "#c92a2a", "ink": "#212529", "muted": "#6c757d",
}

CUSTOM_CSS = """
<style>
#MainMenu, footer {visibility: hidden;}
.block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1280px;}

.po-hero {
  background: linear-gradient(135deg, #1b2a4a 0%, #2f6feb 100%);
  color: #fff; padding: 22px 26px; border-radius: 10px; margin-bottom: 20px;
}
.po-hero h1 {margin: 0 0 6px; font-size: 25px; font-weight: 700; letter-spacing: -.3px;}
.po-hero p {margin: 0; opacity: .9; font-size: 14px;}
.po-chips {margin-top: 12px;}
.po-chip {
  display: inline-block; background: rgba(255,255,255,.16); color: #fff;
  padding: 4px 11px; border-radius: 20px; font-size: 11.5px;
  margin: 3px 5px 0 0; font-weight: 500;
}

.po-card {
  border: 1px solid #e3e6ea; border-radius: 9px; padding: 15px 17px;
  background: #fff; height: 100%;
}
.po-card h4 {margin: 0 0 6px; font-size: 15px;}
.po-card p {margin: 0; font-size: 13px; color: #6c757d; line-height: 1.5;}

.po-badge {
  display: inline-block; padding: 3px 10px; border-radius: 4px;
  font-size: 11.5px; font-weight: 700; letter-spacing: .3px; color: #fff;
}
.po-pass {background: #2f9e44;} .po-fail {background: #c92a2a;}
.po-ai {background: #2f6feb;} .po-rule {background: #6c757d;}
.po-warn {background: #f08c00;}

.po-finding {
  border-left: 4px solid #f08c00; background: #fff9e6;
  padding: 10px 14px; margin: 9px 0; border-radius: 0 5px 5px 0; font-size: 13.5px;
}
.po-finding.critical, .po-finding.high {border-color: #c92a2a; background: #fff5f5;}
.po-finding.low, .po-finding.info {border-color: #2f6feb; background: #f1f6ff;}
.po-finding b {display: block; margin-bottom: 3px;}

section[data-testid="stSidebar"] {background: #f8f9fb; border-right: 1px solid #e3e6ea;}
div[data-testid="stMetricValue"] {font-size: 22px;}
.stTabs [data-baseweb="tab"] {font-size: 14px;}
</style>
"""


def hero(title: str, subtitle: str, chips=None) -> str:
    chip_html = "".join(f'<span class="po-chip">{c}</span>' for c in (chips or []))
    return (f'<div class="po-hero"><h1>{title}</h1><p>{subtitle}</p>'
            f'<div class="po-chips">{chip_html}</div></div>')


def badge(text: str, kind: str = "rule") -> str:
    return f'<span class="po-badge po-{kind}">{text}</span>'
