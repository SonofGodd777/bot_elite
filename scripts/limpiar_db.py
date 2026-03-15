import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
import json, time, os, tempfile

def crear_driver():
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    user_data_dir = os.path.join(tempfile.gettempdir(), "chrome_test")
    os.makedirs(user_data_dir, exist_ok=True)
    options.add_argument(f"--user-data-dir={user_data_dir}")
    return uc.Chrome(options=options, version_main=145)

driver = crear_driver()
# Endpoint de incidencias — aquí están las tarjetas
driver.get("https://api.sofascore.com/api/v1/event/12467549/incidents")
time.sleep(3)
data = json.loads(driver.find_element(By.TAG_NAME, "pre").text)

print("=== INCIDENCIAS DEL PARTIDO ===")
for inc in data.get("incidents", []):
    tipo = inc.get("incidentType", "")
    if "card" in tipo.lower() or "yellow" in tipo.lower():
        print(json.dumps(inc, indent=2))

driver.quit()
input("Presiona Enter...")