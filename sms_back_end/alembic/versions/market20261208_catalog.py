"""Editable research course catalog with immutable reporting keys."""
import json
from alembic import op
from sqlalchemy import text
revision = "market20261208_catalog"
down_revision = "market20261207_admin"
branch_labels = None
depends_on = None
SEED = json.loads("[{\"key\":\"Computer literacy\",\"label\":\"Computer literacy\",\"topics\":[\"Using computers, files and folders\",\"Word processing and spreadsheets\",\"Email, internet research and online safety\"],\"active\":true},{\"key\":\"Programming\",\"label\":\"Programming\",\"topics\":[\"Variables, conditions and loops\",\"Functions, problem solving and debugging\",\"Build small programs and practical projects\"],\"active\":true},{\"key\":\"Web development\",\"label\":\"Web development\",\"topics\":[\"HTML and CSS for responsive websites\",\"JavaScript and interactive pages\",\"Web APIs and publishing a website\"],\"active\":true},{\"key\":\"Mobile development\",\"label\":\"Mobile development\",\"topics\":[\"Mobile interface design\",\"App navigation, forms and data\",\"Build and test a mobile application\"],\"active\":true},{\"key\":\"Cybersecurity\",\"label\":\"Cybersecurity\",\"topics\":[\"Passwords, authentication and safe browsing\",\"Network security and threat awareness\",\"Defensive security in authorized practice labs\"],\"active\":true},{\"key\":\"AI\",\"label\":\"AI\",\"topics\":[\"How artificial intelligence works\",\"Using AI tools responsibly and effectively\",\"Data, basic machine learning and practical AI projects\"],\"active\":true},{\"key\":\"Graphic design\",\"label\":\"Graphic design\",\"topics\":[\"Colour, typography and layout\",\"Digital illustration and image editing\",\"Design posters, branding and social media graphics\"],\"active\":true},{\"key\":\"Networking\",\"label\":\"Networking\",\"topics\":[\"IP addresses, routers and switches\",\"Wi-Fi and local network setup\",\"Network troubleshooting and security basics\"],\"active\":true},{\"key\":\"Hardware repair\",\"label\":\"Hardware repair\",\"topics\":[\"Computer components and safe handling\",\"Diagnosing common hardware problems\",\"Maintenance, upgrades and troubleshooting\"],\"active\":true},{\"key\":\"Digital business\",\"label\":\"Digital business\",\"topics\":[\"Online business models and digital marketing\",\"E-commerce and customer management\",\"Digital payments and basic business planning\"],\"active\":true},{\"key\":\"Other\",\"label\":\"Other\",\"topics\":[\"Explore additional technology learning interests\",\"Help Ithute identify future course offerings\"],\"active\":true}]")

def upgrade():
    op.execute("""CREATE TABLE ithute_research_courses (
      key varchar(120) PRIMARY KEY, label varchar(120) NOT NULL,
      topics jsonb NOT NULL, content text NOT NULL DEFAULT '', active boolean NOT NULL DEFAULT true,
      updated_at timestamptz NOT NULL DEFAULT now())""")
    for row in SEED:
        op.get_bind().execute(text("INSERT INTO ithute_research_courses (key,label,topics,active) VALUES (:key,:label,CAST(:topics AS jsonb),:active)"), {**row, "topics":json.dumps(row["topics"])})

def downgrade():
    op.execute("DROP TABLE ithute_research_courses")
