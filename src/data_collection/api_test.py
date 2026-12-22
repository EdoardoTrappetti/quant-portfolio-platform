import requests

url = "https://api.github.com/repos/EdoardoTrappetti/quant-portfolio-platform"

response = requests.get(url, timeout=15)

print("Status Code:", response.status_code)

if response.status_code == 200:
    data = response.json()

    print("Repository:", data["name"])
    print("Description:", data["description"])
    print("Stars:", data["stargazers_count"])
    print("Language:", data["language"])
else:
    print("Errore nella richiesta:", response.text)