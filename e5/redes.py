"""E5, parte con PyTorch: DKT (LSTM) y SAKT (autoatención), entrenamiento, evaluación y cuantización INT8."""
import io

import numpy as np
import torch
from torch import nn

LARGO_MAX = 100  # las secuencias más largas se parten en ventanas


class DKT(nn.Module):
    """Deep Knowledge Tracing (Piech et al., 2015): LSTM sobre las interacciones (ítem, respuesta)."""

    def __init__(self, n_items, dim=64, oculta=100):
        super().__init__()
        self.n_items = n_items
        self.interaccion = nn.Embedding(2 * n_items + 1, dim, padding_idx=2 * n_items)
        self.lstm = nn.LSTM(dim, oculta, batch_first=True)
        self.salida = nn.Linear(oculta, n_items)

    def forward(self, items, aciertos, objetivo):
        """items/aciertos: interacciones previas [B, L]; objetivo: ítem siguiente [B, L]. Devuelve logits [B, L]."""
        x = self.interaccion(items + self.n_items * aciertos)
        h, _ = self.lstm(x)
        return self.salida(h).gather(2, objetivo.unsqueeze(-1)).squeeze(-1)


class SAKT(nn.Module):
    """Self-Attentive Knowledge Tracing (Pandey y Karypis, 2019), con máscara causal."""

    def __init__(self, n_items, dim=64, cabezas=2, abandono=0.2, largo=LARGO_MAX):
        super().__init__()
        self.n_items = n_items
        self.interaccion = nn.Embedding(2 * n_items + 1, dim, padding_idx=2 * n_items)
        self.ejercicio = nn.Embedding(n_items + 1, dim, padding_idx=n_items)
        self.posicion = nn.Embedding(largo, dim)
        self.atencion = nn.MultiheadAttention(dim, cabezas, dropout=abandono, batch_first=True)
        self.norma1 = nn.LayerNorm(dim)
        self.ffn = nn.Sequential(nn.Linear(dim, dim), nn.ReLU(), nn.Dropout(abandono), nn.Linear(dim, dim))
        self.norma2 = nn.LayerNorm(dim)
        self.salida = nn.Linear(dim, 1)

    def forward(self, items, aciertos, objetivo):
        largo = items.shape[1]
        pos = torch.arange(largo, device=items.device)
        clave = self.interaccion(items + self.n_items * aciertos) + self.posicion(pos)
        consulta = self.ejercicio(objetivo)
        mascara = torch.triu(torch.ones(largo, largo, dtype=torch.bool, device=items.device), diagonal=1)
        a, _ = self.atencion(consulta, clave, clave, attn_mask=mascara, need_weights=False)
        a = self.norma1(a + consulta)
        return self.salida(self.norma2(self.ffn(a) + a)).squeeze(-1)


def ventanas(datos, estudiantes, n_items):
    """Convierte cada secuencia en ventanas de entrada (interacciones previas) y objetivo (siguiente)."""
    salida = []
    for e in estudiantes:
        items, aciertos = datos[e]
        for a in range(0, len(items) - 1, LARGO_MAX):
            i = items[a:a + LARGO_MAX + 1]
            r = aciertos[a:a + LARGO_MAX + 1]
            if len(i) >= 2:
                salida.append((i[:-1], r[:-1], i[1:], r[1:]))
    return salida


def lotes(muestras, tam, n_items, azar=None):
    orden = np.arange(len(muestras))
    if azar is not None:
        azar.shuffle(orden)
    for a in range(0, len(orden), tam):
        grupo = [muestras[k] for k in orden[a:a + tam]]
        largo = max(len(g[0]) for g in grupo)
        forma = (len(grupo), largo)
        items = torch.full(forma, 2 * n_items, dtype=torch.long)  # relleno de interacción
        aciertos = torch.zeros(forma, dtype=torch.long)
        objetivo = torch.full(forma, n_items, dtype=torch.long)
        etiqueta = torch.zeros(forma, dtype=torch.float32)
        mascara = torch.zeros(forma, dtype=torch.bool)
        for k, (i, r, o, y) in enumerate(grupo):
            n = len(i)
            items[k, :n] = torch.tensor(i)
            aciertos[k, :n] = torch.tensor(r)
            objetivo[k, :n] = torch.tensor(o)
            etiqueta[k, :n] = torch.tensor(y, dtype=torch.float32)
            mascara[k, :n] = True
        # El relleno va a la derecha: con LSTM y con la máscara causal no influye en las posiciones reales,
        # y la pérdida y la evaluación solo usan las posiciones marcadas en `mascara`.
        yield items, aciertos, objetivo.clamp(max=n_items - 1), etiqueta, mascara


def predecir(modelo, muestras, n_items, tam=256):
    modelo.eval()
    etiquetas, puntajes = [], []
    with torch.no_grad():
        for items, aciertos, objetivo, etiqueta, mascara in lotes(muestras, tam, n_items):
            p = torch.sigmoid(modelo(items, aciertos, objetivo))
            etiquetas.append(etiqueta[mascara].numpy())
            puntajes.append(p[mascara].numpy())
    return np.concatenate(etiquetas), np.concatenate(puntajes)


def entrenar(modelo, entreno, validacion, n_items, auc, epocas=20, paciencia=3, tam=64, tasa=1e-3, semilla=0):
    """Adam con parada temprana según la AUC de validación. Devuelve el historial por época."""
    azar = np.random.default_rng(semilla)
    opt = torch.optim.Adam(modelo.parameters(), lr=tasa)
    perdida = nn.BCEWithLogitsLoss()
    mejor, estado, sin_mejora, historial = -1.0, None, 0, []
    for epoca in range(epocas):
        modelo.train()
        for items, aciertos, objetivo, etiqueta, mascara in lotes(entreno, tam, n_items, azar):
            opt.zero_grad()
            salida = modelo(items, aciertos, objetivo)
            valor = perdida(salida[mascara], etiqueta[mascara])
            valor.backward()
            opt.step()
        y, p = predecir(modelo, validacion, n_items)
        a = auc(y, p)
        historial.append({"epoca": epoca + 1, "auc_validacion": a})
        if a > mejor + 1e-4:
            mejor, sin_mejora = a, 0
            estado = {k: v.clone() for k, v in modelo.state_dict().items()}
        else:
            sin_mejora += 1
            if sin_mejora >= paciencia:
                break
    if estado is not None:
        modelo.load_state_dict(estado)
    return historial


def cuantizar(modelo):
    """Cuantización dinámica a INT8 de las capas lineales y LSTM (lo que se distribuiría al Terminal)."""
    return torch.ao.quantization.quantize_dynamic(modelo, {nn.Linear, nn.LSTM}, dtype=torch.qint8)


def bytes_modelo(modelo):
    b = io.BytesIO()
    torch.save(modelo.state_dict(), b)
    return b.tell()


def latencias(modelo, muestras, n_items, repeticiones=500, historial=50):
    """Tiempo de una predicción para un estudiante (lote de 1) con hasta `historial` interacciones previas."""
    modelo.eval()
    tiempos = []
    import time

    with torch.no_grad():
        for k in range(repeticiones):
            i, r, o, _ = muestras[k % len(muestras)]
            i, r, o = i[-historial:], r[-historial:], o[-historial:]
            items = torch.tensor([i])
            aciertos = torch.tensor([r])
            objetivo = torch.tensor([o])
            t0 = time.perf_counter()
            modelo(items, aciertos, objetivo)
            tiempos.append((time.perf_counter() - t0) * 1000)
    return tiempos
