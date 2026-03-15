"""
Test rápido para verificar si la API key de Anthropic es válida.
Muestra el error exacto y los modelos disponibles.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import anthropic

key = os.getenv("ANTHROPIC_API_KEY", "")
print(f"Key detectada: {key[:20]}...{key[-6:]}")
print(f"Longitud: {len(key)} caracteres\n")

client = anthropic.Anthropic(api_key=key)

# Lista de modelos a probar
modelos = [
    "claude-3-5-sonnet-20241022",
    "claude-3-haiku-20240307",
    "claude-3-opus-20240229",
    "claude-sonnet-4-5",
]

print("─── Probando modelos disponibles ───")
for modelo in modelos:
    try:
        response = client.messages.create(
            model=modelo,
            max_tokens=10,
            messages=[{"role": "user", "content": "Di 'ok'"}]
        )
        print(f"✅ {modelo} → FUNCIONA")
    except anthropic.AuthenticationError as e:
        print(f"🔑 {modelo} → KEY INVÁLIDA o BANEADA: {e}")
        break  # Si la key es mala, ningún modelo funciona
    except anthropic.NotFoundError as e:
        print(f"❌ {modelo} → Modelo no existe")
    except anthropic.PermissionDeniedError as e:
        print(f"🚫 {modelo} → Sin permisos (plan insuficiente)")
    except anthropic.RateLimitError as e:
        print(f"⏳ {modelo} → Rate limit (key válida pero límite alcanzado)")
    except Exception as e:
        print(f"⚠️  {modelo} → Error: {type(e).__name__}: {e}")

print("\n─── Verificación completa ───")
