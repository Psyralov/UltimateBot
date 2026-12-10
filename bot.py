import discord
from discord.ext import commands, tasks
from discord import app_commands

import json
import os
import time
import re

from datetime import datetime, timezone
from urllib.parse import urlsplit

INTENTS = discord.Intents.all()

client = commands.Bot(
    command_prefix="!",
    intents=INTENTS
)

#JSON

with open(
    "config.json",
    "r",
    encoding="utf-8"
) as archivo:

    config = json.load(archivo)

TOKEN = config["BOT_TOKEN"]
HOST_ROLE_ID = config["ESTUDIANTE_DEFINITIVO_ID"]
VOICE_CATEGORY_ID = config["INGAME_CATEGORY_ID"]
ADMIN_ID = config["ADMIN_ROLE_ID"]
BOT_DEVELOPER_ID = 387765989854543882


if not os.path.exists("partidas.json"):

    with open(
        "partidas.json",
        "w",
        encoding="utf-8"
    ) as archivo:

        json.dump(
            {},
            archivo,
            indent=4,
            ensure_ascii=False
        )


with open(
    "partidas.json",
    "r",
    encoding="utf-8"
) as archivo:

    partidas = json.load(archivo)


# CONSTANTES

UNIVERSAL_TZ = timezone.utc

IMAGEN_PARTIDA = (
    "https://media.discordapp.net/attachments/"
    "1554199273527050270/1554199301243273246/"
    "rq070kf.jfif?ex=6abc0465&is=6abab2e5&"
    "hm=9483976461136175c2f9c3a84c3a9e4ebfffd707"
    "fa0ffcc09e634f4ce9550198&=&format=webp"
)

JUGADORES_NECESARIOS = 16
BUMP_ROLE_ID = config["BUMP_ROLE_ID"]
BUMP_CHANNEL_ID = config["BUMP_CHANNEL_ID"]
GENERAL_CHANNEL_ID = config["GENERAL_CHANNEL_ID"]
DEVTALK_CHANNEL_ID = config["DEVTALK_CHANNEL_ID"]
BUMP_COOLDOWN_SECONDS = 60 * 60
bump_cooldowns = {}
createMatch_cooldowns = {} #TODO: penalizacion para crear partidas
joinMatch_cooldowns = {} #TODO: penalizacion para unirse a partidas


def es_enlace_mensaje_discord(mensaje: str) -> bool:
    enlaces = re.findall(r'https?://[^\s<>]+', mensaje)

    for url in enlaces:
        try:
            enlace = urlsplit(url)
            puerto = enlace.port
        except ValueError:
            continue

        partes = enlace.path.strip("/").split("/")

        if (
            enlace.scheme == "https"
            and enlace.hostname in {
                "discord.com",
                "discordapp.com",
                "canary.discord.com",
                "ptb.discord.com",
            }
            and puerto is None
            and len(partes) == 4
            and partes[0] == "channels"
            and all(parte.isdigit() for parte in partes[1:])
        ):
            return True

    return False


def guardar_partidas():

    with open(
        "partidas.json",
        "w",
        encoding="utf-8"
    ) as archivo:

        json.dump(
            partidas,
            archivo,
            indent=4,
            ensure_ascii=False
        )


def obtener_partida(message_id):

    message_id = int(message_id)

    for partida in partidas.values():

        if partida.get("message_id") == message_id:
            return partida

    return None


def obtener_partida_del_contexto(interaction):

    if interaction.guild is None:
        return None

    for partida in partidas.values():

        if (
            partida.get("guild_id") == interaction.guild.id
            and partida.get("estado") in ("buscando", "en_curso", "organizada")
            and interaction.channel_id in (
                partida.get("thread_id"),
                partida.get("voice_id")
            )
        ):
            return partida

    return None


async def resolver_jugador(guild, consulta):

    consulta = consulta.strip()

    if not consulta:
        return None, "Indica un ID, nombre de usuario o nombre visible."

    identificador = consulta

    if consulta.startswith("<@") and consulta.endswith(">"):
        identificador = consulta[2:-1].lstrip("!")

    if identificador.isdigit():

        usuario = guild.get_member(int(identificador))

        if usuario is not None:
            return usuario, None

        try:
            return await guild.fetch_member(int(identificador)), None

        except discord.NotFound:
            return None, "No encontré a ningún miembro con ese ID."
        except discord.HTTPException:
            return None, "No pude consultar ese ID en Discord. Inténtalo de nuevo."

    consulta_normalizada = consulta.casefold()
    coincidencias = [
        miembro
        for miembro in guild.members
        if consulta_normalizada in {
            miembro.name.casefold(),
            miembro.display_name.casefold(),
            (miembro.global_name or "").casefold()
        }
    ]

    if len(coincidencias) == 1:
        return coincidencias[0], None

    if len(coincidencias) > 1:
        return (
            None,
            "Hay varios miembros con ese nombre. "
            "Usa su ID o mención para identificarlo sin ambigüedad."
        )

    return (
        None,
        "No encontré a ningún miembro con ese nombre. "
        "Puedes usar su ID, nombre de usuario o nombre visible."
    )


async def sincronizar_jugador_partida(
    guild,
    partida,
    usuario,
    agregar
):

    errores = []

    if partida.get("estado") == "en_curso" and partida.get("voice_id"):

        canal_voz = guild.get_channel(partida["voice_id"])

        if canal_voz is None:
            errores.append("no se encontró el canal de voz")
        else:
            try:
                if agregar:
                    await canal_voz.set_permissions(
                        usuario,
                        connect=True,
                        view_channel=True
                    )
                else:
                    await canal_voz.set_permissions(
                        usuario,
                        overwrite=None
                    )
            except discord.HTTPException:
                errores.append("no se actualizaron los permisos de voz")

    if partida.get("thread_id"):

        try:
            thread = await guild.fetch_channel(partida["thread_id"])

            if agregar:
                await thread.add_user(usuario)
            else:
                await thread.remove_user(usuario)

        except discord.HTTPException:
            errores.append("no se actualizó el hilo de la partida")

    canal_id = obtener_canal_partida(partida)
    canal = guild.get_channel(canal_id)

    if canal is None:
        errores.append("no se encontró el canal de publicación")
    else:
        try:
            mensaje = await canal.fetch_message(partida["message_id"])
            await mensaje.edit(
                embed=crear_embed_partida(partida),
                view=crear_vista_partida(partida)
            )
        except discord.HTTPException:
            errores.append("no se pudo actualizar la publicación de la partida")

    return errores



def Es_Admin(usuario: discord.Member) -> bool:
    if usuario.id == BOT_DEVELOPER_ID:
        return True

    if usuario.guild_permissions.administrator:
        return True

    return any(
        rol.id == ADMIN_ID
        for rol in usuario.roles
    )


def generar_lista_jugadores(partida):

    texto = ""

    for numero, jugador in enumerate(
        partida["jugadores"],
        start=1
    ):

        texto += (
            f"{numero}. "
            f"<@{jugador['user_id']}> "
            f"({jugador['personaje']})\n"
        )

    return texto


def generar_cuadro_jugadores(partida):

    cantidad = len(
        partida["jugadores"]
    )

    cuadros = []

    for i in range(JUGADORES_NECESARIOS):

        if i < cantidad:

            cuadros.append(
                ":green_square:"
            )

        else:

            cuadros.append(
                ":black_large_square:"
            )

    return " ".join(cuadros)


def crear_embed_partida(partida):

    es_quick_play = (
        partida["timestamp"] is None
    )

    if es_quick_play:

        color = discord.Color.from_str(
            "#2090f7"
        )

        titulo = (
            f"Partida Quick Play de "
            f"{partida['host_name']}"
        )

    else:

        color = discord.Color.from_str(
            "#14b306"
        )

        titulo = (
            f"Partida programada de "
            f"{partida['host_name']}"
        )

    if partida.get("title", "").strip():

        titulo = partida["title"].strip()

    cantidad = len(
        partida["jugadores"]
    )

    descripcion = (
        f"{cantidad}/{JUGADORES_NECESARIOS} "
        f":busts_in_silhouette:\n"
        f"{generar_cuadro_jugadores(partida)}\n\n"
        f"{generar_lista_jugadores(partida)}"
    )

    if partida["extras"]:

        descripcion += "\n**Extras:**\n"

        for extra in partida["extras"]:

            descripcion += (
                f"<@{extra['user_id']}>\n"
            )

    embed = discord.Embed(
        title=titulo,
        description=descripcion,
        color=color
    )

    reglas = partida["reglas"]

    if not reglas:

        reglas = (
            "No hay reglas establecidas "
            "por el anfitrión de la partida."
        )

    embed.add_field(
        name="Reglas del host",
        value=reglas,
        inline=False
    )

    if partida["timestamp"] is not None:

        embed.add_field(
            name="Fecha y hora de la partida",
            value=(
                f"<t:{partida['timestamp']}:F>"
            ),
            inline=False
        )

    embed.set_image(
        url=IMAGEN_PARTIDA
    )


    embed.set_footer(
        text=(
            f"Host: {partida['host_name']}"
        )
    )

    return embed


async def finalizar_partida_admin(
    interaction,
    partida
):

    guild = interaction.guild


    if partida.get("estado") == "finalizada":

        await interaction.response.send_message(
            "Esta partida ya está finalizada.",
            ephemeral=True
        )

        return


    canal4 = guild.get_channel(
        config["SETUP"]["canal4"]
    )

    if canal4 is None:

        await interaction.response.send_message(
            "No pude encontrar el canal de "
            "partidas finalizadas.",
            ephemeral=True
        )

        return

    embed = crear_embed_partida(
        partida
    )

    await canal4.send(
        embed=embed
    )

    message_id = partida.get(
        "message_id"
    )

    if message_id:

        try:

            mensaje = await guild.get_channel(
                obtener_canal_partida(partida)
            ).fetch_message(
                message_id
            )

            await mensaje.delete()

        except (
            discord.NotFound,
            discord.Forbidden,
            discord.HTTPException,
            AttributeError
        ):

            pass


    thread_id = partida.get(
        "thread_id"
    )

    if thread_id:

        try:

            thread = await guild.fetch_channel(
                thread_id
            )

            if isinstance(
                thread,
                discord.Thread
            ):

                await thread.delete()

        except (
            discord.NotFound,
            discord.Forbidden,
            discord.HTTPException
        ):

            pass


    voice_id = partida.get(
        "voice_id"
    )

    if voice_id:

        try:

            canal_voz = guild.get_channel(
                voice_id
            )

            if canal_voz is not None:

                await canal_voz.delete(
                    reason=(
                        "Partida finalizada "
                        "por administrador."
                    )
                )

        except (
            discord.NotFound,
            discord.Forbidden,
            discord.HTTPException
        ):

            pass


    partida["estado"] = "finalizada"

    guardar_partidas()




def obtener_canal_partida(partida):

    estado = partida.get(
        "estado"
    )


    if estado == "buscando":

        return config["SETUP"]["canal2"]


    if estado == "en_curso":

        return config["SETUP"]["canal3"]


    if estado == "organizada":

        # Una partida programada todavía
        # está en el canal 2.
        return config["SETUP"]["canal2"]


    return config["SETUP"]["canal2"]


async def crear_thread(
    mensaje,
    nombre
):

    thread = await mensaje.create_thread(
        name=nombre
    )

    return thread



# AÑADIR JUGADORES AL THREAD

async def actualizar_miembros_thread(
    thread,
    partida
):

    for jugador in partida["jugadores"]:

        try:

            usuario = thread.guild.get_member(
                jugador["user_id"]
            )

            if usuario is not None:

                await thread.add_user(
                    usuario
                )

        except discord.HTTPException:

            pass

async def crear_canal_voz(
    guild,
    partida
):

    categoria = guild.get_channel(
        VOICE_CATEGORY_ID
    )

    if categoria is None:
        return None

    # DETERMINAR NOMBRE

    nombre_base = "Ingame"
    nombre = nombre_base
    numero = 2

    while discord.utils.get(
        categoria.voice_channels,
        name=nombre
    ) is not None:

        nombre = (
            f"{nombre_base} {numero}"
        )

        numero += 1

    overwrites = {

        guild.default_role: discord.PermissionOverwrite(
            connect=False,
            view_channel=True
        )
    }

    # SOLAMENTE DA ACCESO A LOS JUGADORES DE LA PARTIDA CORRESPONDIENTE

    for jugador in partida["jugadores"]:

        usuario = guild.get_member(
            jugador["user_id"]
        )

        if usuario is None:
            continue

        overwrites[usuario] = (
            discord.PermissionOverwrite(
                connect=True,
                view_channel=True
            )
        )

    # DAR PERMISOS AL BOT Y AL DEVELOPER

    try:

        overwrites[guild.me] = discord.PermissionOverwrite(
            manage_channels=True,
            view_channel=True,
            connect=True
        )

        developer = guild.get_member(
            BOT_DEVELOPER_ID
        )

        if developer is not None:

            overwrites[developer] = discord.PermissionOverwrite(
                manage_channels=True,
                view_channel=True,
                connect=True
            )

    except Exception as error:

        print(
            f"No se pudieron aplicar los overwrites "
            f"del bot/developer: {error}"
        )

    # CREAR CANAL

    canal_voz = await guild.create_voice_channel(
        name=nombre,
        category=categoria,
        overwrites=overwrites
    )

    return canal_voz

async def actualizar_permisos_voz(
    canal_voz,
    partida
):

    guild = canal_voz.guild

    await canal_voz.set_permissions(
        guild.default_role,
        connect=False,
        view_channel=False
    )

    for jugador in partida["jugadores"]:

        usuario = guild.get_member(
            jugador["user_id"]
        )

        if usuario is None:
            continue

        await canal_voz.set_permissions(
            usuario,
            connect=True,
            view_channel=True
        )

def generar_ping_jugadores(partida):

    menciones = []

    for jugador in partida["jugadores"]:

        menciones.append(
            f"<@{jugador['user_id']}>"
        )

    return " ".join(menciones)



class CrearPartidaModal(
    discord.ui.Modal,
    title="Crear partida"
):

    titulo = discord.ui.TextInput(
        label="Título de la partida",
        placeholder="Opcional — deja vacío para usar el título predeterminado",
        required=False,
        max_length=100
    )

    fecha_hora = discord.ui.TextInput(
        label="Fecha y hora (Vacío = partida Quick Play)",
        placeholder=(
            "DD/MM/YYYY HH:MM (Hora UTC) "
            "— <t:??????????:F>"
        ),
        required=False,
        max_length=16
    )

    reglas = discord.ui.TextInput(
        label="Reglas / detalles de la partida",
        placeholder=(
            "Escribe aquí las reglas "
            "de la partida..."
        ),
        required=False,
        style=discord.TextStyle.paragraph,
        max_length=1000
    )

    personaje = discord.ui.TextInput(
        label="Tu personaje",
        placeholder=(
            "Escribe el personaje "
            "que utilizarás"
        ),
        required=True,
        max_length=100
    )

    async def on_submit(
        self,
        interaction: discord.Interaction
    ):
        await interaction.response.defer()

        timestamp = None

        fecha_hora_input = self.fecha_hora.value.strip()

        if fecha_hora_input:

            if fecha_hora_input.startswith("<t:"):

                try:

                    contenido = fecha_hora_input[3:]

                    timestamp_str = contenido.split(":")[0]

                    timestamp = int(timestamp_str)

                except (ValueError, IndexError):

                    await interaction.followup.send(
                        "El timestamp de Discord no es válido.\n\n"
                        "Ejemplo válido:\n"
                        "`<t:1790899020:d>`",
                        ephemeral=True
                    )

                    return

            else:

                try:

                    fecha = datetime.strptime(
                        fecha_hora_input,
                        "%d/%m/%Y %H:%M"
                    )

                    fecha = fecha.replace(
                        tzinfo=UNIVERSAL_TZ
                    )

                    timestamp = int(
                        fecha.timestamp()
                    )

                except ValueError:

                    await interaction.followup.send(
                        "La fecha y hora no tienen "
                        "un formato válido.\n\n"
                        "Puedes utilizar cualquiera "
                        "de estos formatos:\n\n"
                        "`DD/MM/YYYY HH:MM`\n"
                        "Ejemplo: `05/10/2026 21:30`\n\n"
                        "O un timestamp de Discord:\n"
                        "`<t:1790899020:d>`\n\n"
                        "RECUERDA QUE SI QUIERES QUE SEA UNA PARTIDA QUICK PLAY, DEBES DEJAR EL CAMPO **COMPLETAMENTE VACÍO**.",
                        ephemeral=True
                    )

                    return

        canal2_id = config["SETUP"]["canal2"]

        canal2 = interaction.guild.get_channel(
            canal2_id
        )

        if canal2 is None:

            await interaction.followup.send(
                "No pude encontrar el canal "
                "de búsqueda de partidas.",
                ephemeral=True
            )

            return

        partida = {
            "guild_id": interaction.guild.id,

            "host_id": interaction.user.id,

            "host_name": interaction.user.display_name,

            "title": self.titulo.value.strip(),

            "timestamp": timestamp,

            "reglas": self.reglas.value.strip(),

            "jugadores": [
                {
                    "user_id": interaction.user.id,
                    "personaje": self.personaje.value.strip()
                }
            ],

            "extras": [],

            "message_id": None,

            "thread_id": None,

            "voice_id": None,

            "estado": "buscando"
        }

        embed = crear_embed_partida(
            partida
        )

        mensaje = await canal2.send(
            embed=embed,
            view=PartidaView()
        )

        partida["message_id"] = (
            mensaje.id
        )

        thread = await crear_thread(
            mensaje,
            f"Partida - {interaction.user.display_name}"
        )

        partida["thread_id"] = (
            thread.id
        )

        # Añadir host
        await thread.add_user(
            interaction.user
        )

        partidas[str(mensaje.id)] = (
            partida
        )

        guardar_partidas()

        general_channel = interaction.guild.get_channel(
            GENERAL_CHANNEL_ID
        )

        if general_channel is None:

            try:

                general_channel = await interaction.guild.fetch_channel(
                    GENERAL_CHANNEL_ID
                )

            except discord.HTTPException:

                general_channel = None

        if isinstance(
            general_channel,
            (discord.TextChannel, discord.Thread)
        ):

            try:

                await general_channel.send(
                    f"Se ha publicado una nueva partida en <#{canal2_id}>\n"
                )

            except discord.HTTPException:

                await interaction.response.send_message(
                    "Tu partida fue creada correctamente, pero no pude "
                    "publicar el aviso en el canal general. "
                    f"[Ver partida]({mensaje.jump_url})",
                    ephemeral=True
                )

                return

        else:

            await interaction.response.send_message(
                "Tu partida fue creada correctamente, pero no pude "
                "encontrar un canal general válido. "
                f"[Ver partida]({mensaje.jump_url})",
                ephemeral=True
            )

            return

        await interaction.followup.send("Tu partida fue creada correctamente.", ephemeral=True)



class ParticiparModal(
    discord.ui.Modal,
    title="Participar en la partida"
):

    personaje = discord.ui.TextInput(
        label="¿Cuál será tu personaje?",
        placeholder= "Escribe el personaje que utilizarás",
        required=True,
        max_length=100
    )

    async def on_submit(
        self,
        interaction: discord.Interaction
    ):

        message_id = str(
            interaction.message.id
        )

        partida = obtener_partida(
            message_id
        )

        if partida is None:

            await interaction.response.send_message(
                "Esta partida ya no está disponible.",
                ephemeral=True
            )

            return

        jugadores = partida[
            "jugadores"
        ]

        for jugador in jugadores:

            if (
                jugador["user_id"]
                == interaction.user.id
            ):

                await interaction.response.send_message(
                    "Ya estás participando "
                    "en esta partida.",
                    ephemeral=True
                )

                return

        if len(jugadores) >= JUGADORES_NECESARIOS:

            await interaction.response.send_message(
                "La partida ya está completa.",
                ephemeral=True
            )

            return

        jugadores.append(
            {
                "user_id": interaction.user.id,

                "personaje": (
                    self.personaje.value.strip()
                )
            }
        )

        guardar_partidas()

        embed = crear_embed_partida(
            partida
        )

        await interaction.message.edit(
            embed=embed,
            view=PartidaView()
        )
        #Comprobación de jugadores. Si hay 16, comienza.
        if len(jugadores) == JUGADORES_NECESARIOS:
            await interaction.response.send_message(
                "Te has unido correctamente "
                "a la partida.",
                ephemeral=True
            )

            await finalizar_organizacion(
                interaction.guild,
                partida
            )

        else:

            await interaction.response.send_message(
                "Te has unido correctamente "
                "a la partida.",
                ephemeral=True
            )


async def finalizar_organizacion(
    guild,
    partida
):


    if partida["estado"] != "buscando":

        return

    partida["estado"] = "organizada"

    guardar_partidas()

    thread = guild.get_thread(
        partida["thread_id"]
    )

    if thread is None:

        try:

            thread = await guild.fetch_channel(
                partida["thread_id"]
            )

        except discord.HTTPException:

            thread = None

    # QUICK PLAY

    if partida["timestamp"] is None:

        await convertir_quick_play(
            guild,
            partida,
            thread
        )

    # PROGRAMADA

    else:

        if thread is not None:

            await thread.send(
                "Se han encontrado a los 16 participantes. ¡La partida está completamente organizada!"
                f"{generar_ping_jugadores(partida)}\n\n"
            )

        canal2 = guild.get_channel(
            config["SETUP"]["canal2"]
        )

        if canal2 is not None:

            try:

                mensaje = await canal2.fetch_message(
                    partida["message_id"]
                )

                await mensaje.edit(
                    embed=crear_embed_partida(partida),
                    view=crear_vista_partida(partida)
                )

            except discord.HTTPException:

                pass

    guardar_partidas()


async def convertir_quick_play(
    guild,
    partida,
    thread_anterior
):

    await convertir_partida_a_canal_3(
        guild,
        partida,
        thread_anterior,
        "¡La partida está completamente organizada!"
    )


async def convertir_partida_organizada(
    guild,
    partida,
    thread_anterior
):

    await convertir_partida_a_canal_3(
        guild,
        partida,
        thread_anterior,
        "¡La partida está por comenzar!"
    )


async def convertir_partida_a_canal_3(
    guild,
    partida,
    thread_anterior,
    mensaje_inicio
):

    canal2 = guild.get_channel(
        config["SETUP"]["canal2"]
    )

    canal3 = guild.get_channel(
        config["SETUP"]["canal3"]
    )

    if canal3 is None:

        print(
            "No se encontró el canal 3; "
            f"no se movió la partida {partida.get('message_id')}."
        )
        return

    if canal2 is not None:

        try:

            mensaje_antiguo = await canal2.fetch_message(
                partida["message_id"]
            )

            await mensaje_antiguo.delete()

        except discord.HTTPException:

            pass

    if thread_anterior is not None:

        try:

            await thread_anterior.delete()

        except discord.HTTPException:

            pass

    canal_voz = await crear_canal_voz(
        guild,
        partida
    )

    if canal_voz is not None:

        partida["voice_id"] = (
            canal_voz.id
        )

    mensaje_nuevo = await canal3.send(
        embed=crear_embed_partida(
            partida
        ),
        view=crear_vista_partida(partida)
    )

    thread_nuevo = await crear_thread(
        mensaje_nuevo,
        f"Ingame - {partida['host_name']}"
    )

    partida["message_id"] = (
        mensaje_nuevo.id
    )

    partida["thread_id"] = (
        thread_nuevo.id
    )

    await actualizar_miembros_thread(
        thread_nuevo,
        partida
    )


    aviso = (
        f"{generar_ping_jugadores(partida)}\n\n"
        f"{mensaje_inicio}\n"
    )

    if canal_voz is not None:

        aviso += (
            f"También tienen disponible el canal "
            f"de voz {canal_voz.mention} para charlar."
        )

    else:

        aviso += (
            "No se pudo crear el canal de voz."
        )

    await thread_nuevo.send(
        aviso
    )

    partida["estado"] = "en_curso"

    guardar_partidas()


# BOTÓN CREAR PARTIDA

class SetupButton(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="Crear partida",
        style=discord.ButtonStyle.primary,
        custom_id="setup_crear_partida"
    )
    async def crear_partida(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        rol = interaction.guild.get_role(
            HOST_ROLE_ID
        )

        if rol is None:

            await interaction.response.send_message(
                "No pude encontrar el rol requerido.",
                ephemeral=True
            )

            return

        if rol not in interaction.user.roles:

            await interaction.response.send_message(
                "Este comando solo está "
                f"disponible para el rol "
                f"{rol.mention}",
                ephemeral=True
            )

            return

        await interaction.response.send_modal(
            CrearPartidaModal()
        )


def crear_vista_partida(partida):

    if partida.get("estado") == "buscando":
        return PartidaView()

    return PartidaFinalizadaView()


async def manejar_entrada_extra(interaction):

    partida = obtener_partida(interaction.message.id)

    if partida is None or partida.get("estado") not in (
        "buscando",
        "organizada",
        "en_curso"
    ):
        await interaction.response.send_message(
            "Esta partida ya no está disponible.",
            ephemeral=True
        )
        return

    if any(
        jugador["user_id"] == interaction.user.id
        for jugador in partida["jugadores"]
    ):
        await interaction.response.send_message(
            "Ya formas parte de los jugadores de esta partida.",
            ephemeral=True
        )
        return

    extra = next(
        (
            extra
            for extra in partida["extras"]
            if extra["user_id"] == interaction.user.id
        ),
        None
    )

    if extra is None:
        partida["extras"].append({"user_id": interaction.user.id})
        mensaje = "Te has registrado como extra para esta partida."
    else:
        partida["extras"].remove(extra)
        mensaje = "Has dejado de estar registrado como extra."

    guardar_partidas()

    await interaction.message.edit(
        embed=crear_embed_partida(partida),
        view=crear_vista_partida(partida)
    )

    await interaction.response.send_message(
        mensaje,
        ephemeral=True
    )


async def manejar_cancelacion_participacion(interaction):

    partida = obtener_partida(interaction.message.id)

    if partida is None or partida.get("estado") not in (
        "buscando",
        "organizada",
        "en_curso"
    ):
        await interaction.response.send_message(
            "Esta partida ya no está disponible.",
            ephemeral=True
        )
        return

    jugador = next(
        (
            jugador
            for jugador in partida["jugadores"]
            if jugador["user_id"] == interaction.user.id
        ),
        None
    )

    if jugador is None:
        await interaction.response.send_message(
            "No estás participando como jugador. Para dejar de estar "
            "registrado como extra, usa el botón para agregarte/eliminarte "
            "como extra.",
            ephemeral=True
        )
        return

    if interaction.user.id == partida["host_id"]:
        await interaction.response.send_message(
            "El anfitrión no puede cancelar su propia participación.",
            ephemeral=True
        )
        return

    partida["jugadores"].remove(jugador)
    mensaje = "Has cancelado tu participación en la partida."

    guardar_partidas()

    await interaction.message.edit(
        embed=crear_embed_partida(partida),
        view=crear_vista_partida(partida)
    )

    await interaction.response.send_message(
        mensaje,
        ephemeral=True
    )


async def actualizar_vistas_partidas_activas():

    for partida in list(partidas.values()):
        if partida.get("estado") not in (
            "buscando",
            "organizada",
            "en_curso"
        ):
            continue

        guild = client.get_guild(partida["guild_id"])

        if guild is None:
            print(
                "No se pudieron actualizar los botones de la partida "
                f"{partida.get('message_id')}: no se encontró el servidor."
            )
            continue

        canal = guild.get_channel(obtener_canal_partida(partida))

        if canal is None:
            print(
                "No se pudieron actualizar los botones de la partida "
                f"{partida.get('message_id')}: no se encontró el canal."
            )
            continue

        try:
            mensaje = await canal.fetch_message(partida["message_id"])
            await mensaje.edit(
                embed=crear_embed_partida(partida),
                view=crear_vista_partida(partida)
            )
        except discord.NotFound:
            print(
                "No se encontró la publicación activa de la partida "
                f"{partida.get('message_id')}."
            )
        except discord.HTTPException as error:
            print(
                "No se pudieron actualizar los botones de la partida "
                f"{partida.get('message_id')}: {error}"
            )


async def cancelar_partida(interaction):

    partida = obtener_partida(interaction.message.id)

    if partida is None or partida.get("estado") != "buscando":
        await interaction.response.send_message(
            "Esta partida ya no se puede cancelar.",
            ephemeral=True
        )
        return

    if (
        interaction.user.id != partida["host_id"]
        and not Es_Admin(interaction.user)
    ):
        await interaction.response.send_message(
            "Solo el anfitrión o un admin pueden cancelar la partida.",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    if partida.get("thread_id"):
        try:
            thread = await guild.fetch_channel(partida["thread_id"])
            await thread.delete(reason="Partida cancelada por el anfitrión.")
        except discord.NotFound:
            pass
        except discord.HTTPException:
            await interaction.followup.send(
                "No pude eliminar el hilo de la partida; no se canceló. "
                "Inténtalo de nuevo.",
                ephemeral=True
            )
            return

    if partida.get("voice_id"):
        try:
            voice = await guild.fetch_channel(partida["voice_id"])
            await voice.delete(reason="Partida cancelada por el anfitrión.")
        except discord.NotFound:
            pass
        except discord.HTTPException:
            await interaction.followup.send(
                "No pude eliminar el canal de voz; no se canceló. "
                "Inténtalo de nuevo.",
                ephemeral=True
            )
            return

    try:
        await interaction.message.delete()
    except discord.NotFound:
        pass
    except discord.HTTPException:
        await interaction.followup.send(
            "No pude eliminar la publicación; la partida no se canceló. "
            "Inténtalo de nuevo.",
            ephemeral=True
        )
        return

    for clave, partida_guardada in list(partidas.items()):
        if partida_guardada is partida:
            del partidas[clave]

    guardar_partidas()

    await interaction.followup.send(
        "La partida fue cancelada exitosamente.",
        ephemeral=True
    )


async def ejecutar_bump(
    interaction: discord.Interaction,
    mensaje: str,
    ping: bool = True
):

    ahora = time.monotonic()
    ultimo_bump = bump_cooldowns.get(interaction.user.id)

    if ultimo_bump is not None:

        restante = BUMP_COOLDOWN_SECONDS - (
            ahora - ultimo_bump
        )

        if restante > 0:

            segundos = int(restante) + 1
            minutos, segundos = divmod(segundos, 60)

            await interaction.followup.send(
                "Debes esperar "
                f"**{minutos} min {segundos} s** "
                "antes de volver a usar `/bump`.",
                ephemeral=True
            )

            return

    canal = interaction.guild.get_channel(
        BUMP_CHANNEL_ID
    )

    if canal is None:

        try:

            canal = await interaction.guild.fetch_channel(
                BUMP_CHANNEL_ID
            )

        except discord.HTTPException:

            await interaction.followup.send(
                "No pude encontrar el canal donde se envían "
                "las notificaciones.",
                ephemeral=True
            )

            return

    if not isinstance(
        canal,
        (discord.TextChannel, discord.Thread)
    ):

        await interaction.followup.send(
            "El canal configurado para las notificaciones "
            "no es un canal de texto válido.",
            ephemeral=True
        )

        return

    bump_cooldowns[interaction.user.id] = ahora

    try:

        allowed_mentions = discord.AllowedMentions(
            roles=[discord.Object(id=BUMP_ROLE_ID)],
            users=False,
            everyone=False
        )

        embed = discord.Embed(
            title="¡Atención!",
            color=discord.Color.from_str( "#f7ac20"),
            description=mensaje,
        )
        embed.set_footer(text=(f"Notificado por {interaction.user.display_name}"))

        await canal.send(
            content=f"<@&{BUMP_ROLE_ID}>" if ping == True else "",
            embed=embed,
            allowed_mentions=allowed_mentions
        )

    except discord.HTTPException:

        if bump_cooldowns.get(interaction.user.id) == ahora:
            del bump_cooldowns[interaction.user.id]

        await interaction.followup.send(
            "No pude enviar la notificación. "
            "Comprueba que tengo permisos en ese canal.",
            ephemeral=True
        )

        return

    await interaction.followup.send(
        "Notificación enviada correctamente.",
        ephemeral=True
    )
        


class PartidaView(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="Participar",
        style=discord.ButtonStyle.success,
        custom_id="partida_participar"
    )
    async def participar(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        partida = obtener_partida(
            interaction.message.id
        )

        if partida is None:

            await interaction.response.send_message(
                "Esta partida ya no está disponible.",
                ephemeral=True
            )

            return

        if len(partida["jugadores"]) >= JUGADORES_NECESARIOS:

            await interaction.response.send_message(
                "La partida ya está completa.",
                ephemeral=True
            )

            return

        for jugador in partida["jugadores"]:

            if (
                jugador["user_id"]
                == interaction.user.id
            ):

                await interaction.response.send_message(
                    "Ya estás participando "
                    "en esta partida.",
                    ephemeral=True
                )

                return

        await interaction.response.send_modal(
            ParticiparModal()
        )

    @discord.ui.button(
        label="Agregarte/Eliminarte como extra",
        style=discord.ButtonStyle.secondary,
        custom_id="partida_extra"
    )
    async def entrar_como_extra(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await manejar_entrada_extra(interaction)

    @discord.ui.button(
        label="Cancelar participación",
        style=discord.ButtonStyle.danger,
        custom_id="partida_cancelar"
    )
    async def cancelar(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await manejar_cancelacion_participacion(interaction)

    @discord.ui.button(
        label="Cancelar partida",
        style=discord.ButtonStyle.danger,
        custom_id="partida_cancelar_partida"
    )
    async def cancelar_partida_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await cancelar_partida(interaction)


class PartidaFinalizadaView(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="Agregarte/Eliminarte como extra",
        style=discord.ButtonStyle.secondary,
        custom_id="partida_extra"
    )
    async def entrar_como_extra(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await manejar_entrada_extra(interaction)

    @discord.ui.button(
        label="Partida finalizada",
        style=discord.ButtonStyle.primary,
        custom_id="partida_finalizada"
    )
    async def finalizar(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        partida = obtener_partida(
            interaction.message.id
        )

        if partida is None:

            await interaction.response.send_message(
                "No pude encontrar esta partida.",
                ephemeral=True
            )

            return

        if (
            interaction.user.id != partida["host_id"]
            and not Es_Admin(interaction.user)
        ):
            await interaction.response.send_message(
                "Solo el anfitrión de la partida "
                "o un admin pueden finalizar la partida.",
                ephemeral=True
            )

            return

        
        await interaction.response.send_message(
                    "Intentando finalizar tu partida...",
                    ephemeral=True
                )

        
        canal4 = interaction.guild.get_channel(
            config["SETUP"]["canal4"]
        )

        if canal4 is None:

            await interaction.response.send_message(
                "No pude encontrar el canal "
                "de partidas finalizadas.",
                ephemeral=True
            )

            return

        await canal4.send(
            embed=crear_embed_partida(
                partida
            )
        )

        try:

            await interaction.message.delete()

        except discord.HTTPException:

            pass

        if partida.get("thread_id"):

            try:

                thread = await interaction.guild.fetch_channel(
                    partida["thread_id"]
                )

                await thread.delete()

            except discord.HTTPException:

                pass

        if partida.get("voice_id"):

            try:

                voice = interaction.guild.get_channel(
                    partida["voice_id"]
                )

                if voice is not None:

                    await voice.delete()

            except discord.HTTPException:

                pass

        partida["estado"] = "finalizada"

        guardar_partidas()



class BumpConfirmView(discord.ui.View):

    def __init__(self, mensaje: str, usuario_id: int, ping:bool):
        super().__init__(timeout=60)

        self.mensaje = mensaje
        self.usuario_id = usuario_id
        self.ping = ping

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:

        if interaction.user.id != self.usuario_id:

            await interaction.response.send_message(
                "Solo quien ejecutó `/bump` puede "
                "responder a esta confirmación.",
                ephemeral=True
            )

            return False

        return True

    @discord.ui.button(
        label="Sí",
        emoji="✅",
        style=discord.ButtonStyle.success
    )
    async def confirmar(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await interaction.response.edit_message(
            content="Confirmado...",
            view=None
        )

        await ejecutar_bump(
            interaction,
            self.mensaje,
            self.ping
        )

    @discord.ui.button(
        label="No",
        emoji="❌",
        style=discord.ButtonStyle.danger
    )
    async def cancelar(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await interaction.response.edit_message(
            content=(
                "Utilizar el comando sin ser anfitrión "
                "podría conllevar un castigo.\n\n"
                "Pídele al anfitrión de tu partida que "
                "utilice el /bump."
            ),
            view=None
        )




@client.tree.command(
    name="help",
    description="Muestra cómo usar los comandos del bot."
)
async def help_command(
    interaction: discord.Interaction
):

    embed = discord.Embed(
        title="Ayuda del bot",
        description=(
            "Usa los siguientes comandos para gestionar "
            "partidas. Los comandos de HOST se usan "
            "dentro del canal de voz de la partida."
        ),
        color=discord.Color.blue()
    )
    embed.add_field(
        name="/enlistar jugador:<ID, usuario o nombre visible> (SOLO HOST)",
        value=(
            "Añade un jugador desde el hilo o canal de voz de la partida. "
            "Disponible mientras está buscando jugadores o en curso."
        ),
        inline=False
    )
    embed.add_field(
        name="/desenlistar jugador:<ID, usuario o nombre visible> (SOLO HOST)",
        value=(
            "Quita un jugador desde el hilo o canal de voz de la partida. "
            "Disponible mientras está buscando jugadores o en curso."
        ),
        inline=False
    )
    embed.add_field(
        name="/agregar usuario:<usuario> (SOLO HOST)",
        value=(
            "Añade un usuario desde el canal de voz actual. "
            "Para gestionar la lista desde el hilo durante la búsqueda, "
            "usa /enlistar."
        ),
        inline=False
    )
    embed.add_field(
        name="/eliminar usuario:<usuario> (SOLO HOST)",
        value=(
            "Quita a un participante de la partida del canal "
            "de voz actual. Solo puede usarlo el anfitrión."
        ),
        inline=False
    )
    embed.add_field(
        name="/finalizar_partida message_id:<ID> (SOLO ADMINS)",
        value=(
            "Fuerza la finalización y archiva la partida cuyo mensaje tenga "
            "el ID. Requiere permisos de administrador."
        ),
        inline=False
    )
    embed.add_field(
        name="/bump mensaje:<enlace> (PLANEADO PARA HOSTS)",
        value=(
            "Notifica a los jugadores para que revisen las "
            "partidas en búsqueda. Debes proporcionar un enlace "
            "al mensaje de la partida. "
            "Tiene un tiempo de espera de 60 minutos por usuario."
        ),
        inline=False
    )
    embed.add_field(
        name="Crear y participar en partidas",
        value=(
            "En el canal de partidas, usa **Crear partida** y "
            "completa el formulario. En una publicación de "
            "partida, **Participar** te une como jugador. **Agregarte/"
            "Eliminarte como extra** alterna tu registro como suplente, "
            "incluso durante la partida, hasta que finalice. "
            "**Cancelar participación** te quita de la lista de jugadores."
        ),
        inline=False
    )
    embed.add_field(
        name="Cancelar partida (anfitrión o admin)",
        value=(
            "Durante la búsqueda, el anfitrión o un admin pueden cancelar "
            "la partida. Se eliminan la publicación y el hilo sin archivarla "
            "en el canal de partidas finalizadas."
        ),
        inline=False
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


@client.tree.command(
    name="agregar",
    description="Agrega un usuario a la partida.(HOST)"
)
@app_commands.describe(
    usuario="Usuario que quieres agregar"
)
async def agregar(
    interaction: discord.Interaction,
    usuario: discord.Member
):

    if not isinstance(
        interaction.channel,
        discord.VoiceChannel
    ):

        await interaction.response.send_message(
            "Este comando solamente puede "
            "utilizarse dentro del canal de voz "
            "correspondiente a la partida.",
            ephemeral=True
        )

        return

    partida = None

    for datos in partidas.values():

        if datos.get(
            "voice_id"
        ) == interaction.channel.id:

            partida = datos
            break

    if partida is None:

        await interaction.response.send_message(
            "Este canal de voz no está asociado "
            "a ninguna partida.",
            ephemeral=True
        )

        return

    if (
        interaction.user.id
        != partida["host_id"]
    ):

        await interaction.response.send_message(
            "Solo el anfitrión puede utilizar "
            "este comando.",
            ephemeral=True
        )

        return

    for jugador in partida["jugadores"]:

        if (
            jugador["user_id"]
            == usuario.id
        ):

            await interaction.response.send_message(
                "Ese usuario ya forma parte "
                "de la partida.",
                ephemeral=True
            )

            return

    partida["jugadores"].append(
        {
            "user_id": usuario.id,
            "personaje": "Invitado"
        }
    )

    guardar_partidas()

    await interaction.channel.set_permissions(
        usuario,
        connect=True,
        view_channel=True
    )

    if partida.get("thread_id"):

        try:

            thread = await interaction.guild.fetch_channel(
                partida["thread_id"]
            )

            await thread.add_user(
                usuario
            )

        except discord.HTTPException:

            pass

    await interaction.response.send_message(
        f"{usuario.mention} ha sido agregado "
        "a la partida."
    )


@client.tree.command(
    name="finalizar_partida",
    description="Finaliza y archiva una partida.(ADMIN)"
)
@app_commands.describe(
    message_id="ID del mensaje de la partida."
)
async def finalizar_partida(
    interaction: discord.Interaction,
    message_id: str
):


    if not Es_Admin(interaction.user):

        await interaction.response.send_message(
            "No tienes permisos para utilizar "
            "este comando.",
            ephemeral=True
        )

        return


    try:

        message_id_int = int(message_id)

    except ValueError:

        await interaction.response.send_message(
            "El Message ID proporcionado no es válido.",
            ephemeral=True
        )

        return

    await interaction.response.send_message(
                "Intentando finalizar la partida...",
                ephemeral=True
            )


    partida = obtener_partida(message_id)

    if partida is None:

        await interaction.response.send_message(
            "No encontré ninguna partida registrada "
            "con ese Message ID.",
            ephemeral=True
        )

        return

    await finalizar_partida_admin(
        interaction,
        partida
    )


@client.tree.command(
    name="eliminar",
    description="Expulsa un usuario de la partida.(HOST)"
)
@app_commands.describe(
    usuario="Usuario que quieres expulsar"
)
async def eliminar(
    interaction: discord.Interaction,
    usuario: discord.Member
):

    if not isinstance(
        interaction.channel,
        discord.VoiceChannel
    ):

        await interaction.response.send_message(
            "Este comando solamente puede "
            "utilizarse dentro del canal de voz "
            "correspondiente a la partida.",
            ephemeral=True
        )

        return

    partida = None

    for datos in partidas.values():

        if datos.get(
            "voice_id"
        ) == interaction.channel.id:

            partida = datos
            break

    if partida is None:

        await interaction.response.send_message(
            "Este canal de voz no está asociado "
            "a ninguna partida. Asegurate de que sea un canal 'ingame' creado por el bot.",
            ephemeral=True
        )

        return

    if (
        interaction.user.id
        != partida["host_id"]
    ):

        await interaction.response.send_message(
            "Solo el anfitrión puede utilizar "
            "este comando.",
            ephemeral=True
        )

        return

    if usuario.id == partida["host_id"]:

        await interaction.response.send_message(
            "El anfitrión no puede ser eliminado "
            "de su propia partida.",
            ephemeral=True
        )

        return

    jugador_encontrado = None

    for jugador in partida["jugadores"]:

        if (
            jugador["user_id"]
            == usuario.id
        ):

            jugador_encontrado = jugador
            break

    if jugador_encontrado is None:

        await interaction.response.send_message(
            "Ese usuario no forma parte "
            "de la partida.",
            ephemeral=True
        )

        return

    partida["jugadores"].remove(
        jugador_encontrado
    )

    guardar_partidas()

    await interaction.channel.set_permissions(
        usuario,
        overwrite=None
    )

    if partida.get("thread_id"):

        try:

            thread = await interaction.guild.fetch_channel(
                partida["thread_id"]
            )

            await thread.remove_user(
                usuario
            )

        except discord.HTTPException:

            pass

    await interaction.response.send_message(
        f"{usuario.mention} ha sido eliminado "
        "de la partida."
    )



@client.tree.command(
    name="enlistar",
    description="Añade un jugador a la lista tu partida (HOST)"
)
@app_commands.describe(
    jugador="Jugador que deseas añadir",
    personaje="Personaje que utilizará el jugador enlistado (OPCIONAL)"
)
async def enlistar(
    interaction: discord.Interaction,
    jugador: discord.Member = None,
    personaje: str = "Invitado por host"
):

    if interaction.guild is None:
        await interaction.response.send_message(
            "Este comando solo puede utilizarse dentro del servidor.",
            ephemeral=True
        )
        return

    partida = obtener_partida_del_contexto(interaction)

    if partida is None:
        await interaction.response.send_message(
            "Usa este comando dentro del hilo o canal de voz "
            "de una partida que esté buscando jugadores o en curso.",
            ephemeral=True
        )
        return

    if interaction.user.id != partida["host_id"] and not Es_Admin(interaction.user):
        await interaction.response.send_message(
            "Solo el anfitrión de esta partida puede utilizar "
            "este comando.",
            ephemeral=True
        )
        return

    if len(partida["jugadores"]) >= JUGADORES_NECESARIOS:
        await interaction.response.send_message(
            "La partida ya tiene el máximo de jugadores.",
            ephemeral=True
        )
        return

    usuario = jugador or interaction.user

    if any(
        participante["user_id"] == usuario.id
        for participante in partida["jugadores"]
    ):
        await interaction.response.send_message(
            "Ese usuario ya forma parte de la partida.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    partida["extras"] = [
        extra
        for extra in partida["extras"]
        if extra["user_id"] != usuario.id
    ]

    partida["jugadores"].append(
        {
            "user_id": usuario.id,
            "personaje": personaje
        }
    )

    guardar_partidas()

    errores = await sincronizar_jugador_partida(
        interaction.guild,
        partida,
        usuario,
        agregar=True
    )

    respuesta = f"{usuario.mention} ha sido añadido a la partida."

    if errores:
        respuesta += (
            "\nLa lista se actualizó, pero " + "; ".join(errores) + "."
        )

    await interaction.followup.send(respuesta, ephemeral=True)

    if partida["estado"] == "buscando" and len(
        partida["jugadores"]
    ) == JUGADORES_NECESARIOS:
        await finalizar_organizacion(interaction.guild, partida)




@client.tree.command(
    name="desenlistar",
    description="Quita un jugador de la lista de tu partida.(HOST)"
)
@app_commands.describe(
    jugador="Jugador que deseas quitar"
)
async def desenlistar(
    interaction: discord.Interaction,
    jugador: discord.Member = None
):

    if interaction.guild is None:
        await interaction.response.send_message(
            "Este comando solo puede utilizarse dentro del servidor.",
            ephemeral=True
        )
        return

    partida = obtener_partida_del_contexto(interaction)

    if partida is None:
        await interaction.response.send_message(
            "Usa este comando dentro del hilo o canal de voz "
            "de una partida que esté buscando jugadores o en curso.",
            ephemeral=True
        )
        return

    if interaction.user.id != partida["host_id"] and not Es_Admin(interaction.user):
        await interaction.response.send_message(
            "Solo el anfitrión de esta partida puede utilizar "
            "este comando.",
            ephemeral=True
        )
        return

    usuario = jugador or interaction.user

    if usuario.id == partida["host_id"]:
        await interaction.response.send_message(
            "El anfitrión no puede ser eliminado de su propia partida.",
            ephemeral=True
        )
        return

    participante = next(
        (
            miembro
            for miembro in partida["jugadores"]
            if miembro["user_id"] == usuario.id
        ),
        None
    )

    if participante is None:
        await interaction.response.send_message(
            "Ese usuario no forma parte de la partida.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    partida["jugadores"].remove(participante)
    guardar_partidas()

    errores = await sincronizar_jugador_partida(
        interaction.guild,
        partida,
        usuario,
        agregar=False
    )

    respuesta = f"{usuario.mention} ha sido quitado de la partida."

    if errores:
        respuesta += (
            "\nLa lista se actualizó, pero " + "; ".join(errores) + "."
        )

    await interaction.followup.send(respuesta, ephemeral=True)



@client.tree.command(
    name="setup",
    description="Configura los canales del sistema.(ADMIN)"
)
@app_commands.describe(
    canal1="ID del canal principal",
    canal2="ID del canal de búsqueda de partidas",
    canal3="ID del canal de partidas en curso",
    canal4="ID del canal de partidas finalizadas"
)
async def setup(
    interaction: discord.Interaction,
    canal1: str,
    canal2: str,
    canal3: str,
    canal4: str
):

    if not Es_Admin(interaction.user):

            await interaction.response.send_message(
                "No tienes permisos para utilizar "
                "este comando.",
                ephemeral=True
            )

            return

    try:

        canal1_id = int(canal1)
        canal2_id = int(canal2)
        canal3_id = int(canal3)
        canal4_id = int(canal4)

    except ValueError:

        await interaction.response.send_message(
            "Uno de los IDs de canal no es válido.",
            ephemeral=True
        )

        return

    canal1_obj = interaction.guild.get_channel(
        canal1_id
    )

    if canal1_obj is None:

        await interaction.response.send_message(
            "No pude encontrar el canal 1.",
            ephemeral=True
        )

        return

    config["SETUP"] = {

        "canal1": canal1_id,

        "canal2": canal2_id,

        "canal3": canal3_id,

        "canal4": canal4_id
    }

    with open(
        "config.json",
        "w",
        encoding="utf-8"
    ) as archivo:

        json.dump(
            config,
            archivo,
            indent=4,
            ensure_ascii=False
        )

    embed = discord.Embed(
        title="¿Quieres organizar una partida?",
        description=(
            "¡Presiona el botón para "
            "convertirte en un anfitrión!"
        ),
        color=discord.Color.blue()
    )
    embed.set_image(url="https://media.discordapp.net/attachments/1554199273527050270/1554214219996733540/k4rxmhw.jpg?ex=6abc1249&is=6abac0c9&hm=dc7d6b4181b7392d79f40be0a457d6de2df8d31d318cbb454fadc6100952e144&=&format=webp")

    await canal1_obj.send(
        embed=embed,
        view=SetupButton()
    )

    await interaction.response.send_message(
        "El sistema fue configurado correctamente.",
        ephemeral=True
    )


@client.tree.command(
    name="bump",
    description="Notifica a los jugadores de una partida en búsqueda."
)
@app_commands.describe(
    mensaje="Enlace al mensaje de la partida.",
    ping="¿Quieres que el comando haga ping?"
)
async def bump(
    interaction: discord.Interaction,
    mensaje: str,
    ping: bool = True
):

    if not es_enlace_mensaje_discord(mensaje):

        await interaction.response.send_message(
            "Ups... ¡Para usar /bump, necesitas "
            "[adjuntar un mensaje](https://media.discordapp.net/attachments/"
            "1554199273527050270/1558192719199731722/"
            "qrsp32j.gif?ex=6aca8b8e&is=6ac93a0e&"
            "hm=30f3141f88c4fbbc58ab982dd88c10a5367b06cfe94d45235c2478922d10e56a&=) "
            "hacia tu partida!",
            ephemeral=True
        )

        return

    if interaction.guild is None:

        await interaction.response.send_message(
            "Este comando solo puede utilizarse "
            "dentro de un servidor.",
            ephemeral=True
        )

        return
#TODO: CUANDO EL BOT SEA LA ÚNICA VIA PARA BUSCAR PARTIDAS, REACTIVAR ESTA OPCIÓN.
#    partida_activa = any(
#        partida.get("guild_id") == interaction.guild_id
#        and partida.get("host_id") == interaction.user.id
#        and partida.get("estado") == "buscando"
#        for partida in partidas.values()
#    )

#    if not partida_activa:
#
#        await interaction.response.send_message(
#            "Solo el anfitrión de una partida que está "
#            "buscando jugadores puede utilizar este comando.",
#            ephemeral=True
#        )
#
#        return

        # Solicitar confirmación antes de ejecutar el bump
    await interaction.response.send_message(
        "¿Eres el anfitrión de esta partida?",
        view=BumpConfirmView(
            mensaje=mensaje,
            usuario_id=interaction.user.id,
            ping=ping
        ),
        ephemeral=True
    )



@client.tree.command(
    name="devtalk",
    description="Devtalk. (DEV)"
)
@app_commands.describe(
    mensaje="..."
)
async def devtalk(
    interaction: discord.Interaction,
    mensaje: str
):

    if interaction.guild is None:

        await interaction.response.send_message(
            "Este comando solo puede utilizarse "
            "dentro de un servidor.",
            ephemeral=True
        )

        return

    if interaction.user.id != BOT_DEVELOPER_ID:

        await interaction.response.send_message(
            "No tienes permiso para utilizar este comando.",
            ephemeral=True
        )

        return

    await interaction.response.defer(
        ephemeral=True
    )

    canal = interaction.guild.get_channel(
        GENERAL_CHANNEL_ID
    )

    if canal is None:

        try:

            canal = await interaction.guild.fetch_channel(
                GENERAL_CHANNEL_ID
            )

        except discord.HTTPException:

            await interaction.followup.send(
                "No pude encontrar el canal general.",
                ephemeral=True
            )

            return

    if not isinstance(
        canal,
        (discord.TextChannel, discord.Thread)
    ):

        await interaction.followup.send(
            "El canal configurado como general "
            "no es un canal de texto válido.",
            ephemeral=True
        )

        return

    canal2 = interaction.guild.get_channel(
        DEVTALK_CHANNEL_ID
    )

    if canal2 is None:

        try:

            canal2 = await interaction.guild.fetch_channel(
                DEVTALK_CHANNEL_ID
            )

        except discord.HTTPException:

            await interaction.followup.send(
                "No pude encontrar el canal general.",
                ephemeral=True
            )

            return

    if not isinstance(
        canal2,
        (discord.TextChannel, discord.Thread)
    ):

        await interaction.followup.send(
            "El canal configurado como general "
            "no es un canal de texto válido.",
            ephemeral=True
        )

        return

    try:

        embed = discord.Embed(
            title="Mensaje del desarrollador",
            description=mensaje,
            color=discord.Color.from_str("#afff58")
        )

        embed.set_footer(
            text="Hablar con Psyra para presentar consultas o errores."
        )

        embed.set_thumbnail(
            url=interaction.user.display_avatar.url
        )

        await canal.send(
            embed=embed
        )
        await canal2.send(
            embed=embed
        )

    except discord.HTTPException:

        await interaction.followup.send(
            "No pude enviar el mensaje. "
            "Comprueba que tengo permisos en el canal general.",
            ephemeral=True
        )

        return

    await interaction.followup.send(
        "Mensaje del desarrollador enviado correctamente.",
        ephemeral=True
    )







@client.event
async def on_ready():

    print(
        f"Conectado como {client.user}"
    )

    await client.change_presence(
        activity=discord.Game(
            name="Escribe /help"
        )
    )

    client.add_view(
        SetupButton()
    )

    client.add_view(
        PartidaView()
    )

    client.add_view(
        PartidaFinalizadaView()
    )

    await actualizar_vistas_partidas_activas()

    if not revisar_partidas_organizadas.is_running():
        revisar_partidas_organizadas.start()

    try:

        synced = await client.tree.sync()

        print(
            f"Comandos sincronizados: "
            f"{len(synced)}"
        )

    except Exception as error:

        print(
            f"Error sincronizando comandos: "
            f"{error}"
        )




@tasks.loop(minutes=1)
async def revisar_partidas_organizadas():

    ahora = int(time.time())

    for partida in list(partidas.values()):
        timestamp = partida.get("timestamp")

        if (
            partida.get("estado") != "organizada"
            or not isinstance(timestamp, int)
            or len(partida.get("jugadores", [])) < JUGADORES_NECESARIOS
            or timestamp > ahora + 5 * 60
        ):
            continue

        guild = client.get_guild(partida["guild_id"])

        if guild is None:
            print(
                "No se pudo iniciar la partida organizada: "
                f"no se encontró el servidor {partida['guild_id']}."
            )
            continue

        thread = None
        if partida.get("thread_id"):
            thread = guild.get_thread(partida["thread_id"])

            if thread is None:
                try:
                    thread = await guild.fetch_channel(partida["thread_id"])
                except discord.NotFound:
                    pass
                except discord.HTTPException as error:
                    print(
                        "No se pudo consultar el hilo de la partida "
                        f"{partida.get('message_id')}: {error}"
                    )
                    continue

        try:
            await convertir_partida_organizada(
                guild,
                partida,
                thread
            )
        except discord.HTTPException as error:
            print(
                "No se pudo iniciar la partida organizada "
                f"{partida.get('message_id')}: {error}"
            )


@revisar_partidas_organizadas.before_loop
async def antes_de_revisar_partidas_organizadas():
    await client.wait_until_ready()


client.run(TOKEN)