"""Guardado del estado de la central en una base de datos Postgres (Neon).

Si en Railway existe la variable DATABASE_URL, la central guarda ahí todo lo que antes guardaba en el Volume:
la lista de PC, los chats vinculados, lo que se borró, los ajustes y los avisos guardados de la noche.
Además lleva un historial: en la tabla «versiones_pc» queda qué versión del Armador ha tenido cada PC y desde cuándo.

La clave de la base NUNCA va en el código ni en el .zip: solo en la variable DATABASE_URL de Railway.
"""
import threading
import time


class AlmacenPg:
    def __init__(self, url, log=None):
        self.url = url
        self.log = log or (lambda m, l="info": None)
        self.listo = False                      # ¿ya se creó/verificó el esquema?
        self.ultimo_error = ""
        self._cv = threading.Condition()
        self._pend = None                       # último guardado pendiente (el más nuevo reemplaza al anterior)
        self._hilo = None
        self._mutex = threading.Lock()          # una sola escritura a la vez

    # ── conexión ──
    def _conectar(self):
        import psycopg                          # se importa aquí para que la central arranque aunque falte el paquete
        return psycopg.connect(self.url, connect_timeout=8, autocommit=True)

    def _preparar(self, con):
        con.execute("""CREATE TABLE IF NOT EXISTS estado_central (
                          clave TEXT PRIMARY KEY, valor TEXT NOT NULL, actualizado TIMESTAMPTZ NOT NULL DEFAULT now())""")
        con.execute("""CREATE TABLE IF NOT EXISTS versiones_pc (
                          pc TEXT NOT NULL, version TEXT NOT NULL,
                          primera_vez TIMESTAMPTZ NOT NULL DEFAULT now(), ultima_vez TIMESTAMPTZ NOT NULL DEFAULT now(),
                          PRIMARY KEY (pc, version))""")
        con.execute("""CREATE TABLE IF NOT EXISTS pcs_registrados (
                          pc TEXT PRIMARY KEY, primera_vez TIMESTAMPTZ NOT NULL DEFAULT now(),
                          ultima_vez TIMESTAMPTZ NOT NULL DEFAULT now(), version TEXT NOT NULL DEFAULT '')""")
        con.execute("""CREATE TABLE IF NOT EXISTS descargas (
                          pc TEXT NOT NULL, caso TEXT NOT NULL, codigo TEXT NOT NULL DEFAULT '', ips TEXT NOT NULL DEFAULT '',
                          resultado TEXT NOT NULL DEFAULT 'ok', ts TIMESTAMPTZ NOT NULL,
                          PRIMARY KEY (pc, caso, ts, resultado))""")
        con.execute("CREATE INDEX IF NOT EXISTS descargas_ts ON descargas (ts)")
        con.execute("""CREATE TABLE IF NOT EXISTS log_pc (
                          pc TEXT NOT NULL, sesion BIGINT NOT NULL, n INTEGER NOT NULL, ts TIMESTAMPTZ NOT NULL,
                          nivel TEXT NOT NULL DEFAULT 'info', msg TEXT NOT NULL DEFAULT '',
                          PRIMARY KEY (pc, sesion, n))""")
        con.execute("CREATE INDEX IF NOT EXISTS log_pc_ts ON log_pc (ts)")
        self.listo = True

    def _con_reintentos(self, fn, intentos=3):
        """Neon se «duerme» si no se usa: la primera conexión puede tardar o fallar; se reintenta."""
        for i in range(intentos):
            try:
                with self._conectar() as con:
                    if not self.listo:
                        self._preparar(con)
                    r = fn(con)
                self.ultimo_error = ""
                return True, r
            except Exception as e:
                self.ultimo_error = f"{type(e).__name__}: {str(e)[:160]}".replace(self.url, "***")
                if i < intentos - 1:
                    time.sleep(1.5 * (i + 1))
        return False, None

    # ── lectura ──
    def leer(self):
        """(ok, texto): ok=False si NO se pudo hablar con la base; texto=None si la base está vacía."""
        def f(con):
            fila = con.execute("SELECT valor FROM estado_central WHERE clave = 'central'").fetchone()
            return fila[0] if fila else None
        return self._con_reintentos(f)

    def leer_registrados(self):
        """(ok, {pc: version}) con los PC de la tabla pcs_registrados. Solo se borran a mano, con un script en la base."""
        def f(con):
            return {pc: ver for pc, ver in con.execute("SELECT pc, version FROM pcs_registrados")}
        return self._con_reintentos(f)

    def reiniciar_registro(self, marca):
        """Empezar de cero UNA sola vez: borra pcs_registrados y versiones_pc y deja anotada la marca en la misma operación
        (si la marca ya está, no toca nada). Devuelve (ok, se_reinicio)."""
        def f(con):
            with con.transaction():
                fila = con.execute("SELECT valor FROM estado_central WHERE clave = 'base_registro'").fetchone()
                if fila and fila[0] == marca:
                    return False
                con.execute("DELETE FROM pcs_registrados")
                con.execute("DELETE FROM versiones_pc")
                con.execute("""INSERT INTO estado_central (clave, valor, actualizado) VALUES ('base_registro', %s, now())
                               ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado = now()""", (marca,))
                return True
        with self._mutex:
            ok, hizo = self._con_reintentos(f)
        return ok, bool(hizo)

    # ── control de descargas (una fila por descarga terminada, o por caso con error) ──
    def insertar_descargas(self, filas):
        """filas: [(pc, caso, codigo, ips, resultado, ts_epoch)]. Lo que ya estaba (misma PC, caso, hora y resultado) se ignora. Devuelve ok."""
        if not filas:
            return True
        def f(con):
            with con.transaction():
                for pc, caso, codigo, ips, resultado, ts in filas:
                    con.execute("""INSERT INTO descargas (pc, caso, codigo, ips, resultado, ts) VALUES (%s, %s, %s, %s, %s, to_timestamp(%s))
                                   ON CONFLICT DO NOTHING""", (pc, caso, codigo, ips, resultado, ts))
        with self._mutex:
            ok, _ = self._con_reintentos(f)
        return ok

    def contar_descargas(self, desde=None, hasta=None):
        """(ok, [(pc, codigo, ips, resultado, cantidad, ultima_epoch)]) entre dos instantes (epoch); None = sin límite."""
        def f(con):
            cond, par = [], []
            if desde is not None:
                cond.append("ts >= to_timestamp(%s)"); par.append(desde)
            if hasta is not None:
                cond.append("ts < to_timestamp(%s)"); par.append(hasta)
            q = ("SELECT pc, codigo, ips, resultado, COUNT(*), EXTRACT(EPOCH FROM MAX(ts)) FROM descargas"
                 + (" WHERE " + " AND ".join(cond) if cond else "") + " GROUP BY pc, codigo, ips, resultado")
            return [(a, b, c, d, int(e), float(g)) for a, b, c, d, e, g in con.execute(q, par).fetchall()]
        return self._con_reintentos(f)

    # ── log general: las líneas importantes de todos los PC, con la hora y el nombre del PC ──
    def insertar_logs(self, filas, dias=30):
        """filas: [(pc, sesion, n, ts_epoch, nivel, msg)]. Lo que ya estaba (mismo PC, sesión y número) se ignora.
        De vez en cuando (cada 6 horas) borra lo que tiene más de «dias» días. Devuelve ok."""
        if not filas:
            return True
        limpiar = (time.time() - getattr(self, "_ult_limpieza_log", 0)) > 6 * 3600
        def f(con):
            with con.transaction():
                for pc, sesion, n, ts, nivel, msg in filas:
                    con.execute("""INSERT INTO log_pc (pc, sesion, n, ts, nivel, msg) VALUES (%s, %s, %s, to_timestamp(%s), %s, %s)
                                   ON CONFLICT DO NOTHING""", (pc, sesion, n, ts, nivel, msg))
            if limpiar and dias:
                con.execute("DELETE FROM log_pc WHERE ts < now() - make_interval(days => %s)", (int(dias),))
        with self._mutex:
            ok, _ = self._con_reintentos(f)
        if ok and limpiar:
            self._ult_limpieza_log = time.time()
        return ok

    def leer_logs(self, desde=None, hasta=None, limite=30000, pcs=None):
        """(ok, [(pc, ts_epoch, nivel, msg)]) entre dos instantes (epoch), del más viejo al más nuevo (solo los PC de «pcs», si se da). Si hay más de «limite», quedan los más nuevos."""
        def f(con):
            cond, par = [], []
            if desde is not None:
                cond.append("ts >= to_timestamp(%s)"); par.append(desde)
            if hasta is not None:
                cond.append("ts < to_timestamp(%s)"); par.append(hasta)
            if pcs:
                cond.append("pc = ANY(%s)"); par.append(list(pcs))
            q = ("SELECT pc, EXTRACT(EPOCH FROM ts), nivel, msg FROM log_pc" + (" WHERE " + " AND ".join(cond) if cond else "")
                 + " ORDER BY ts DESC, n DESC LIMIT %s")
            filas = [(a, float(b), c, d) for a, b, c, d in con.execute(q, par + [int(limite)]).fetchall()]
            filas.reverse()
            return filas
        return self._con_reintentos(f)

    def renombrar_pc(self, viejo, nuevo):
        """Cambia el nombre de un PC en pcs_registrados y versiones_pc (si el nombre nuevo ya existía, se funde con él). Devuelve ok."""
        def f(con):
            with con.transaction():
                con.execute("DELETE FROM pcs_registrados WHERE pc = %s", (nuevo,))      # si el nombre nuevo ya estaba, se reemplaza
                con.execute("UPDATE pcs_registrados SET pc = %s WHERE pc = %s", (nuevo, viejo))
                con.execute("""INSERT INTO versiones_pc (pc, version, primera_vez, ultima_vez)
                               SELECT %s, version, primera_vez, ultima_vez FROM versiones_pc WHERE pc = %s
                               ON CONFLICT (pc, version) DO UPDATE SET ultima_vez = GREATEST(versiones_pc.ultima_vez, EXCLUDED.ultima_vez),
                                                                      primera_vez = LEAST(versiones_pc.primera_vez, EXCLUDED.primera_vez)""", (nuevo, viejo))
                con.execute("DELETE FROM versiones_pc WHERE pc = %s", (viejo,))
                con.execute("""INSERT INTO descargas (pc, caso, codigo, ips, resultado, ts)
                               SELECT %s, caso, codigo, ips, resultado, ts FROM descargas WHERE pc = %s ON CONFLICT DO NOTHING""", (nuevo, viejo))
                con.execute("DELETE FROM descargas WHERE pc = %s", (viejo,))     # las descargas pasan al nombre nuevo
                con.execute("""INSERT INTO log_pc (pc, sesion, n, ts, nivel, msg)
                               SELECT %s, sesion, n, ts, nivel, msg FROM log_pc WHERE pc = %s ON CONFLICT DO NOTHING""", (nuevo, viejo))
                con.execute("DELETE FROM log_pc WHERE pc = %s", (viejo,))        # el log también pasa al nombre nuevo
                return True
        with self._mutex:
            ok, _ = self._con_reintentos(f)
        return ok

    # ── escritura ──
    def _escribir(self, texto, versiones, registro=()):
        def f(con):
            with con.transaction():                  # el estado y el registro de PC se guardan juntos o no se guarda nada
                con.execute("""INSERT INTO estado_central (clave, valor, actualizado) VALUES ('central', %s, now())
                               ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado = now()""", (texto,))
                for pc, ver, ts in versiones:
                    con.execute("""INSERT INTO versiones_pc (pc, version, ultima_vez) VALUES (%s, %s, to_timestamp(%s))
                                   ON CONFLICT (pc, version) DO UPDATE SET ultima_vez = GREATEST(versiones_pc.ultima_vez, EXCLUDED.ultima_vez)""",
                                (pc, ver, ts or time.time()))
                for pc, ver, ts in registro:
                    con.execute("""INSERT INTO pcs_registrados (pc, version, ultima_vez) VALUES (%s, %s, to_timestamp(%s))
                                   ON CONFLICT (pc) DO UPDATE SET ultima_vez = GREATEST(pcs_registrados.ultima_vez, EXCLUDED.ultima_vez),
                                       version = CASE WHEN EXCLUDED.version <> '' THEN EXCLUDED.version ELSE pcs_registrados.version END""",
                                (pc, ver or "", ts or time.time()))
        with self._mutex:
            ok, _ = self._con_reintentos(f, intentos=2)
        if not ok:
            self.log(f"No se pudo guardar en la base de datos: {self.ultimo_error}", "warn")
        return ok

    def escribir_ya(self, texto, versiones, registro=()):
        """Guarda en este mismo momento (se usa al apagar la central o tras /vincular, /borrar…)."""
        return self._escribir(texto, versiones, registro)

    def encolar(self, texto, versiones, registro=()):
        """Guarda en segundo plano para no frenar los avisos si la red está lenta."""
        with self._cv:
            self._pend = (texto, versiones, registro)
            if self._hilo is None or not self._hilo.is_alive():
                self._hilo = threading.Thread(target=self._bucle, daemon=True)
                self._hilo.start()
            self._cv.notify()

    def _bucle(self):
        while True:
            with self._cv:
                if self._pend is None:
                    self._cv.wait(timeout=30)
                    if self._pend is None:
                        return                  # nada que hacer: el hilo termina y se crea otro cuando haga falta
                texto, versiones, registro = self._pend
                self._pend = None
            self._escribir(texto, versiones, registro)
