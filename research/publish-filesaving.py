# ================================================================
# Redefine-Amro02-file publish
# ================================================================


import os
import re
import glob
import shutil
import logging
import traceback
import subprocess
import tempfile
import datetime


import maya.cmds as cmds
import maya.api.OpenMaya as om


# ---------------- MAYA SHELF BUTTON METADATA ----------------

name = "A03_Pub"
icon = "playblast.png"
tooltip = "Create a versioned ForReview scene copy and H.264 playblast."






# ---------------- CONFIGURATION ----------------


LOCAL_FOLDER_NAME = "ForReview"


REVIEW_ROOT = "/projects/AMRO2/User/SupApproved"


PLAYBLAST_QUALITY = 100
PLAYBLAST_PERCENT = 100


# ------------------------------------------------




LOG = logging.getLogger("forreview_playblast")


if not LOG.handlers:
    LOG.setLevel(logging.INFO)


    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s | FORREVIEW | %(levelname)s | %(message)s"
    ))
    LOG.addHandler(handler)




def info(message):
    LOG.info(message)




def show_error(message):
    LOG.error(message)


    try:
        cmds.confirmDialog(
            title="ForReview - Error",
            message=str(message),
            button=["OK"],
            defaultButton="OK"
        )
    except Exception:
        pass




# ================================================================
# SCENE AND VERSION HANDLING
# ================================================================


def get_source_scene():
    path = cmds.file(query=True, sceneName=True)


    if not path:
        raise RuntimeError(
            "The current scene has never been saved. "
            "Save it in its shot folder first."
        )


    path = os.path.abspath(path)


    if not os.path.isfile(path):
        raise RuntimeError(
            "The current scene file does not exist:\n" + path
        )


    extension = os.path.splitext(path)[1].lower()


    if extension not in (".ma", ".mb"):
        raise RuntimeError(
            "Unsupported Maya scene extension: " + extension
        )


    return path



def select_department():
    """
    Ask the artist which department is being published.
    Returns the naming token, or None when the artist closes/cancels.
    """
    result = cmds.confirmDialog(
        title="Publish Department",
        message="Select the department for this publish:",
        button=["Blocking", "Animation", "Close"],
        defaultButton="Blocking",
        cancelButton="Close",
        dismissString="Close"
    )

    department_tokens = {
        "Blocking": "blc-blocking",
        "Animation": "ani-animation"
    }

    return department_tokens.get(result)


def extract_shot_name(filename):
    """
    Extract a shot token such as q0690_s010 from the current scene name.
    Expected source example: q0690_s010_scenePrep_v001.ma
    """
    stem = os.path.splitext(os.path.basename(filename))[0]
    matches = re.findall(
        r"(?<![A-Za-z0-9])(q\d+_s\d+)(?![A-Za-z0-9])",
        stem,
        re.IGNORECASE
    )

    unique_matches = []
    for item in matches:
        if item.lower() not in [value.lower() for value in unique_matches]:
            unique_matches.append(item)

    if len(unique_matches) != 1:
        raise RuntimeError(
            "Could not identify one unique shot name from the current Maya "
            "filename. Expected a name containing q####_s###, for example "
            "q0690_s010_scenePrep_v001.ma.\\n\\nCurrent file: " + filename
        )

    return unique_matches[0].lower()



def get_base_name(filename):
    """
    q0310_s050_scenePrep_v001.ma
    -> q0310_s050_scenePrep


    Prevents duplicated version suffixes.
    """
    stem = os.path.splitext(os.path.basename(filename))[0]


    match = re.match(
        r"^(.*)_v(\d+)$",
        stem,
        re.IGNORECASE
    )


    if match:
        return match.group(1)


    return stem




def find_next_publish_version(shot_folder, review_folder, base, extension):
    """
    Select the next version after checking both the shot folder and
    ForReview. A version is considered occupied if its .ma/.mb scene
    or .mov exists in either location. Published output is always .ma.
    """
    highest_version = 0

    for folder in (shot_folder, review_folder):
        if not os.path.isdir(folder):
            continue

        try:
            filenames = os.listdir(folder)
        except OSError as exc:
            raise RuntimeError(
                "Unable to inspect version folder:\\n{}\\n{}".format(
                    folder, exc
                )
            )

        for filename in filenames:
            stem, ext = os.path.splitext(filename)
            if ext.lower() not in (".ma", ".mb", ".mov"):
                continue

            match = re.match(
                r"^{}_v(\d+)$".format(re.escape(base)),
                stem,
                re.IGNORECASE
            )
            if match:
                highest_version = max(
                    highest_version, int(match.group(1))
                )

    version = highest_version + 1

    while True:
        version_stem = "{}_v{:03d}".format(base, version)
        shot_scene = os.path.join(
            shot_folder, version_stem + extension
        )
        review_scene = os.path.join(
            review_folder, version_stem + extension
        )
        review_movie = os.path.join(
            review_folder, version_stem + ".mov"
        )

        if not any(os.path.exists(p) for p in (
            shot_scene, review_scene, review_movie
        )):
            return version_stem, shot_scene, review_scene, review_movie

        version += 1



def find_unique_review_path(review_folder, filename):
    """
    Never overwrite a review file.


    First choice:
        q0310_s050_scenePrep_v001.mov


    If already present:
        q0310_s050_scenePrep_v001_review_v002.mov
        q0310_s050_scenePrep_v001_review_v003.mov
    """
    original_path = os.path.join(review_folder, filename)


    if not os.path.exists(original_path):
        return original_path


    stem, extension = os.path.splitext(filename)
    version = 2


    while True:
        candidate_name = "{}_review_v{:03d}{}".format(
            stem, version, extension
        )


        candidate_path = os.path.join(
            review_folder, candidate_name
        )


        if not os.path.exists(candidate_path):
            return candidate_path


        version += 1




# ================================================================
# CAMERA SELECTION
# ================================================================


def get_camera_choices():
    result = []
    seen = set()


    for shape in cmds.ls(type="camera", long=True) or []:
        parents = cmds.listRelatives(
            shape,
            parent=True,
            fullPath=True
        ) or []


        if not parents:
            continue


        transform = parents[0]


        try:
            if cmds.camera(
                shape,
                query=True,
                startupCamera=True
            ):
                continue
        except Exception:
            pass


        if transform in seen:
            continue


        seen.add(transform)


        short_name = transform.rsplit("|", 1)[-1]


        result.append((short_name, transform))


    return sorted(
        result,
        key=lambda item: item[0].lower()
    )




def select_camera():
    cameras = get_camera_choices()


    if not cameras:
        raise RuntimeError(
            "No usable cameras were found in the scene."
        )


    labels = [item[0] for item in cameras]
    full_paths = [item[1] for item in cameras]


    result = {"camera": None}


    def build_ui():
        cmds.columnLayout(
            adjustableColumn=True,
            rowSpacing=8,
            columnAttach=("both", 8)
        )


        cmds.text(
            label="Select the camera for the playblast"
        )


        cmds.optionMenu(
            "forReviewCameraMenu",
            width=280
        )


        for label in labels:
            cmds.menuItem(label=label)


        cmds.separator(height=8, style="in")


        cmds.rowLayout(
            numberOfColumns=2,
            adjustableColumn=1,
            columnWidth2=(180, 90)
        )


        def accept(*args):
            selected = cmds.optionMenu(
                "forReviewCameraMenu",
                query=True,
                value=True
            )


            result["camera"] = full_paths[
                labels.index(selected)
            ]


            cmds.layoutDialog(dismiss="OK")


        def cancel(*args):
            cmds.layoutDialog(dismiss="CANCEL")


        cmds.button(
            label="Continue",
            command=accept
        )


        cmds.button(
            label="Cancel",
            command=cancel
        )


        cmds.setParent("..")
        cmds.setParent("..")


    status = cmds.layoutDialog(
        title="ForReview - Camera Selection",
        ui=build_ui
    )


    if status != "OK":
        return None


    return result["camera"]




# ================================================================
# AUDIO
# ================================================================


def find_audio_node():
    try:
        sound = cmds.playbackOptions(
            query=True,
            sound=True
        )


        if sound and cmds.objExists(sound):
            if cmds.nodeType(sound) == "audio":
                return sound


    except Exception:
        pass


    audio_nodes = cmds.ls(type="audio") or []


    if len(audio_nodes) == 1:
        return audio_nodes[0]


    if len(audio_nodes) > 1:
        info(
            "Multiple audio nodes found, but no unambiguous "
            "playback sound is configured."
        )


    return None




def get_audio_file(sound):
    if not sound or not cmds.objExists(sound):
        return None


    for attr in ("filename", "fileName"):
        plug = sound + "." + attr


        if not cmds.objExists(plug):
            continue


        try:
            path = cmds.getAttr(plug)


            if not path:
                continue


            path = os.path.expanduser(path)


            if not os.path.isabs(path):
                workspace = cmds.workspace(
                    query=True,
                    rootDirectory=True
                )
                path = os.path.join(workspace, path)


            path = os.path.abspath(path)


            if os.path.isfile(path):
                return path


            info("Audio source file not found: " + path)


        except Exception:
            pass


    return None




# ================================================================
# VIEWPORT AND POLYGON-ONLY DISPLAY
# ================================================================


def get_model_panel():
    panel = cmds.getPanel(withFocus=True)


    if panel and cmds.getPanel(typeOf=panel) == "modelPanel":
        return panel


    for panel in cmds.getPanel(type="modelPanel") or []:
        try:
            if cmds.modelPanel(
                panel,
                query=True,
                exists=True
            ):
                return panel
        except Exception:
            pass


    raise RuntimeError(
        "No Maya viewport was found. Open a model panel and retry."
    )




DISPLAY_FLAGS = (
    "polymeshes",
    "nurbsCurves",
    "nurbsSurfaces",
    "subdivSurfaces",
    "planes",
    "lights",
    "cameras",
    "controlVertices",
    "hulls",
    "grid",
    "joints",
    "ikHandles",
    "deformers",
    "dynamics",
    "locators",
    "dimensions",
    "handles",
    "pivots",
    "textures",
    "strokes",
    "follicles",
    "nCloths",
    "nParticles",
    "nRigids",
    "motionTrails",
    "pluginShapes",
    "clipGhosts",
    "greasePencils",
    "hud",
    "manipulators",
)




def capture_viewport(panel):
    state = {}


    for flag in DISPLAY_FLAGS:
        try:
            value = cmds.modelEditor(
                panel,
                query=True,
                **{flag: True}
            )


            state[flag] = value


        except Exception:
            pass


    for flag in (
        "displayAppearance",
        "displayTextures",
        "wireframeOnShaded",
        "selectionHiliteDisplay",
        "backfaceCulling",
    ):
        try:
            state[flag] = cmds.modelEditor(
                panel,
                query=True,
                **{flag: True}
            )


        except Exception:
            pass


    return state




def apply_polygon_only(panel):
    """
    Enable polygon meshes and disable standard non-polygon
    viewport display categories for the playblast.
    """
    previous_state = capture_viewport(panel)


    settings = {
        flag: False
        for flag in DISPLAY_FLAGS
    }


    settings["polymeshes"] = True


    cmds.modelEditor(
        panel,
        edit=True,
        **settings
    )


    try:
        cmds.modelEditor(
            panel,
            edit=True,
            selectionHiliteDisplay=False,
            displayAppearance="smoothShaded",
            displayTextures=True,
            wireframeOnShaded=False
        )
    except Exception:
        pass


    try:
        cmds.grid(toggle=False)
    except Exception:
        pass


    cmds.refresh(force=True)


    return previous_state




def restore_viewport(panel, state):
    for flag, value in state.items():
        try:
            cmds.modelEditor(
                panel,
                edit=True,
                **{flag: value}
            )
        except Exception:
            pass




# ================================================================
# SAVE A SEPARATE MAYA SCENE COPY
# ================================================================


def save_scene_as_new_version(destination):
    """
    Save the current Maya scene as a new version in the shot folder.
    Maya remains on this newly saved version.
    """
    if os.path.exists(destination):
        raise RuntimeError(
            "Refusing to overwrite existing shot scene:\\n" + destination
        )

    old_scene_name = cmds.file(query=True, sceneName=True)
    extension = os.path.splitext(destination)[1].lower()
    if extension != ".ma":
        raise RuntimeError(
            "Published Maya scenes must use the .ma extension: " + destination
        )
    maya_type = "mayaAscii"

    try:
        cmds.file(rename=destination)
        cmds.file(save=True, type=maya_type, force=False)

        if not os.path.isfile(destination):
            raise RuntimeError(
                "Maya save completed, but the new shot scene is missing."
            )
        if os.path.getsize(destination) <= 0:
            raise RuntimeError("The newly saved Maya scene is empty.")

    except Exception:
        # If Save As fails, restore the previous scene name in Maya.
        try:
            cmds.file(rename=old_scene_name)
        except Exception:
            pass
        raise

    info("New shot version saved and is now the current scene: " + destination)
    return destination


def copy_scene_to_forreview(source_scene, destination_scene):
    """Copy the new shot scene into ForReview without overwriting."""
    if not os.path.isfile(source_scene):
        raise RuntimeError(
            "New shot scene is missing; cannot copy to ForReview:\\n"
            + source_scene
        )

    if os.path.exists(destination_scene):
        raise RuntimeError(
            "Refusing to overwrite existing ForReview scene:\\n"
            + destination_scene
        )

    try:
        with open(source_scene, "rb") as source:
            with open(destination_scene, "xb") as target:
                shutil.copyfileobj(source, target)
        shutil.copystat(source_scene, destination_scene)

        if (
            os.path.getsize(source_scene) != os.path.getsize(destination_scene)
            or os.path.getsize(destination_scene) <= 0
        ):
            raise RuntimeError(
                "ForReview scene copy validation failed."
            )
    except Exception:
        try:
            if os.path.isfile(destination_scene):
                os.remove(destination_scene)
        except Exception:
            pass
        raise

    info("ForReview scene copy created: " + destination_scene)
    return destination_scene



# ================================================================
# FRAME RATE
# ================================================================


def get_frame_rate():
    unit = cmds.currentUnit(
        query=True,
        time=True
    )


    known_rates = {
        "game": 15.0,
        "film": 24.0,
        "pal": 25.0,
        "ntsc": 30.0,
        "show": 48.0,
        "palf": 50.0,
        "ntscf": 60.0,
    }


    if unit in known_rates:
        return known_rates[unit]


    match = re.match(
        r"^(\d+(?:\.\d+)?)fps$",
        unit
    )


    if match:
        return float(match.group(1))


    try:
        seconds = om.MTime(
            1.0,
            om.MTime.uiUnit()
        ).asUnits(om.MTime.kSeconds)


        return 1.0 / seconds


    except Exception:
        raise RuntimeError(
            "Unable to determine scene frame rate: " + unit
        )




# ================================================================
# PLAYBLAST PNG SEQUENCE
# ================================================================


def create_png_sequence(folder, panel, camera, audio):
    start = cmds.playbackOptions(
        query=True,
        minTime=True
    )


    end = cmds.playbackOptions(
        query=True,
        maxTime=True
    )


    if end < start:
        raise RuntimeError(
            "Playback end frame is before start frame."
        )


    width = int(cmds.getAttr("defaultResolution.width"))
    height = int(cmds.getAttr("defaultResolution.height"))


    if width <= 0 or height <= 0:
        raise RuntimeError(
            "Render-settings resolution is invalid."
        )


    sequence_dir = tempfile.mkdtemp(
        prefix=".forreview_frames_",
        dir=folder
    )


    prefix = os.path.join(
        sequence_dir,
        "frame"
    )


    try:
        previous_camera = cmds.modelEditor(
            panel,
            query=True,
            camera=True
        )
    except Exception:
        previous_camera = None


    previous_state = None


    try:
        cmds.modelEditor(
            panel,
            edit=True,
            camera=camera
        )


        # Apply polygon-only settings before rendering frames.
        previous_state = apply_polygon_only(panel)


        args = {
            "format": "image",
            "compression": "png",
            "filename": prefix,
            "startTime": start,
            "endTime": end,
            "percent": PLAYBLAST_PERCENT,
            "quality": PLAYBLAST_QUALITY,
            "widthHeight": (width, height),
            "showOrnaments": False,
            "viewer": False,
            "rawFrameNumbers": True,
            "offScreen": True,
            "offScreenViewportUpdate": True,
            "editorPanelName": panel,
            "throwOnError": True,
        }


        if audio:
            args["sound"] = audio


        info("Starting polygon-only playblast.")
        info("Camera: " + camera)
        info("Frame range: {} - {}".format(start, end))
        info("Resolution: {} x {}".format(width, height))


        returned = cmds.playblast(**args)


        info("Maya playblast returned: {!r}".format(returned))


        files = [
            path
            for path in glob.glob(prefix + ".*.png")
            if os.path.isfile(path)
            and os.path.getsize(path) > 0
        ]


        if not files:
            info(
                "Sequence directory contents: {}".format(
                    os.listdir(sequence_dir)
                )
            )


            raise RuntimeError(
                "Maya did not create PNG frames. "
                "Check the Script Editor for playblast errors."
            )


        numbered = []


        for path in files:
            match = re.search(
                r"\.(\d+)\.png$",
                path
            )


            if match:
                numbered.append((
                    int(match.group(1)),
                    path,
                    len(match.group(1))
                ))


        if not numbered:
            raise RuntimeError(
                "PNG files exist, but frame numbering could not "
                "be determined."
            )


        numbered.sort(key=lambda item: item[0])


        first_frame = numbered[0][0]


        padding = max(
            item[2] for item in numbered
        )


        info("PNG frames created: {}".format(len(numbered)))


        return (
            sequence_dir,
            prefix,
            first_frame,
            padding,
            start,
            end,
            width,
            height
        )


    except Exception:
        shutil.rmtree(
            sequence_dir,
            ignore_errors=True
        )
        raise


    finally:
        # Restore the artist's original viewport settings.
        if previous_state is not None:
            restore_viewport(panel, previous_state)


        if previous_camera and cmds.objExists(previous_camera):
            try:
                cmds.modelEditor(
                    panel,
                    edit=True,
                    camera=previous_camera
                )
            except Exception:
                pass


        try:
            cmds.refresh(force=True)
        except Exception:
            pass




# ================================================================
# H.264 ENCODING
# ================================================================


def encode_h264(
    ffmpeg,
    prefix,
    padding,
    first_frame,
    start,
    end,
    fps,
    audio_path,
    output_path
):
    if os.path.exists(output_path):
        raise RuntimeError(
            "Refusing to overwrite existing MOV:\n"
            + output_path
        )


    frame_pattern = prefix + ".%0{}d.png".format(padding)


    command = [
        ffmpeg,
        "-hide_banner",
        "-y",
        "-framerate", str(fps),
        "-start_number", str(first_frame),
        "-i", frame_pattern,
    ]


    use_audio = (
        audio_path
        and os.path.isfile(audio_path)
    )


    if use_audio:
        command += ["-i", audio_path]


    command += ["-map", "0:v:0"]


    if use_audio:
        command += ["-map", "1:a:0?"]


    frame_count = int(round(end - start + 1))


    command += [
        "-frames:v", str(frame_count),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "12",
        "-pix_fmt", "yuv420p",
    ]


    if use_audio:
        command += [
            "-c:a", "aac",
            "-b:a", "192k",
        ]


    command += [
        "-movflags", "+faststart",
        output_path
    ]


    info("Encoding H.264 MOV.")


    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True
    )


    if result.returncode != 0:
        raise RuntimeError(
            "FFmpeg encoding failed:\n"
            + result.stderr[-6000:]
        )


    if (
        not os.path.isfile(output_path)
        or os.path.getsize(output_path) <= 0
    ):
        raise RuntimeError(
            "Final MOV is missing or empty."
        )


    info("H.264 MOV created: " + output_path)




# ================================================================
# DAILY REVIEW FOLDER + SAFE COPY
# ================================================================


def create_review_folder():
    """
    Use the local system date when the shelf button runs.
    Format: YYYYMMDD
    """
    date_folder_name = datetime.date.today().strftime("%Y%m%d")


    review_folder = os.path.join(
        REVIEW_ROOT,
        date_folder_name
    )


    if not os.path.exists(REVIEW_ROOT):
        raise RuntimeError(
            "SupApproved root does not exist:\n"
            + REVIEW_ROOT
        )


    if not os.path.isdir(REVIEW_ROOT):
        raise RuntimeError(
            "SupApproved root is not a directory:\n"
            + REVIEW_ROOT
        )


    if not os.path.isdir(review_folder):
        try:
            os.makedirs(review_folder)
            info("Created daily review folder: " + review_folder)
        except OSError:
            # Another artist/process may have created it concurrently.
            if not os.path.isdir(review_folder):
                raise


    if not os.access(review_folder, os.W_OK):
        raise RuntimeError(
            "No write permission for daily review folder:\n"
            + review_folder
        )


    return review_folder




def copy_to_supapproved(local_movie):
    """
    Copy only after the local MOV has been validated.
    Never overwrite a destination file.
    Keep the local movie if copying fails.
    """
    if not os.path.isfile(local_movie):
        raise RuntimeError(
            "Local playblast is missing:\n" + local_movie
        )


    if os.path.getsize(local_movie) <= 0:
        raise RuntimeError(
            "Local playblast is empty:\n" + local_movie
        )


    review_folder = create_review_folder()


    filename = os.path.basename(local_movie)


    destination = find_unique_review_path(
        review_folder,
        filename
    )


    # Exclusive file creation protects against overwriting a file
    # created by another process after the destination was selected.
    try:
        with open(local_movie, "rb") as source:
            with open(destination, "xb") as target:
                shutil.copyfileobj(source, target)


        shutil.copystat(local_movie, destination)


        source_size = os.path.getsize(local_movie)
        destination_size = os.path.getsize(destination)


        if source_size != destination_size:
            raise RuntimeError(
                "Review copy size does not match the local MOV."
            )


        if destination_size <= 0:
            raise RuntimeError(
                "Review copy is empty."
            )


    except Exception:
        # Remove only a partial file created by this operation.
        # Never delete a pre-existing review movie.
        try:
            if os.path.isfile(destination):
                if (
                    os.path.getsize(destination)
                    != os.path.getsize(local_movie)
                ):
                    os.remove(destination)
        except Exception:
            pass


        raise


    info("Review copy completed: " + destination)


    return destination




# ================================================================
# MAIN
# ================================================================


def run_forreview():
    sequence_dir = None
    local_movie = None
    review_movie = None


    try:
        info("=" * 65)
        info("Starting ForReview playblast process.")


        original_scene = get_source_scene()


        shot_folder = os.path.dirname(original_scene)

        # If the current scene is already inside ForReview, use its
        # parent shot folder. This prevents ForReview/ForReview nesting.
        while os.path.basename(os.path.normpath(shot_folder)).lower() == LOCAL_FOLDER_NAME.lower():
            shot_folder = os.path.dirname(os.path.normpath(shot_folder))

        original_filename = os.path.basename(original_scene)
        extension = os.path.splitext(original_filename)[1].lower()


        ffmpeg = shutil.which("ffmpeg")


        if not ffmpeg:
            raise RuntimeError(
                "FFmpeg is not available in Maya's PATH. "
                "Ask pipeline/IT to expose FFmpeg, then retry."
            )


        output_folder = os.path.join(
            shot_folder,
            LOCAL_FOLDER_NAME
        )


        if not os.path.isdir(output_folder):
            os.makedirs(output_folder)


        if not os.access(output_folder, os.W_OK):
            raise RuntimeError(
                "No write permission for:\n" + output_folder
            )


        camera = select_camera()


        if not camera:
            info("Cancelled by user.")
            return


        # Ask for the department before creating any publish files.
        department = select_department()
        if not department:
            info("Publish cancelled by user from department selection.")
            return

        # The current scene is expected to contain a shot token such as
        # q0690_s010_scenePrep_v001. Build the required publish naming.
        shot_name = extract_shot_name(original_filename)
        base = "am2_ft01_{}_{}_base".format(shot_name, department)

        # Published scene versions are always Maya ASCII (.ma).
        publish_extension = ".ma"

        stem, shot_scene, scene_copy, local_movie = find_next_publish_version(
            shot_folder,
            output_folder,
            base,
            publish_extension
        )

        info("Original scene: " + original_scene)
        info("Department: " + department)
        info("Extracted shot name: " + shot_name)
        info("New shot version: " + shot_scene)
        info("ForReview scene copy: " + scene_copy)
        info("ForReview MOV: " + local_movie)

        # 1. Save As the next version in the shot folder.
        # Maya remains open on this new version.
        save_scene_as_new_version(shot_scene)

        # 2. Copy that exact version into ForReview.
        copy_scene_to_forreview(shot_scene, scene_copy)


        panel = get_model_panel()


        audio_node = find_audio_node()
        audio_path = get_audio_file(audio_node)


        if audio_node and not audio_path:
            info(
                "Audio node exists, but its source file could not "
                "be resolved. Final MOV may be silent."
            )


        fps = get_frame_rate()


        (
            sequence_dir,
            prefix,
            first_frame,
            padding,
            start,
            end,
            width,
            height
        ) = create_png_sequence(
            output_folder,
            panel,
            camera,
            audio_node
        )


        encode_h264(
            ffmpeg,
            prefix,
            padding,
            first_frame,
            start,
            end,
            fps,
            audio_path,
            local_movie
        )


        # Only copy after the final local MOV has been verified.
        review_movie = copy_to_supapproved(local_movie)


        message = (
            "ForReview completed successfully.\\n\\n"
            "New shot scene (current Maya scene):\\n{}\\n\\n"
            "ForReview scene copy:\\n{}\\n\\n"
            "ForReview MOV:\\n{}\\n\\n"
            "SupApproved MOV copy:\\n{}\\n\\n"
            "Resolution: {} x {}\\n"
            "Frame range: {} - {}\\n"
            "FPS: {}\\n"
            "Audio source: {}"
        ).format(
            shot_scene,
            scene_copy,
            local_movie,
            review_movie,
            width,
            height,
            start,
            end,
            fps,
            audio_path or "No resolved audio file"
        )


        info(message.replace("\n", " | "))


        cmds.confirmDialog(
            title="ForReview - Completed",
            message=message,
            button=["OK"],
            defaultButton="OK"
        )


    except Exception as exc:
        LOG.error(traceback.format_exc())


        message = (
            "ForReview process failed:\n\n{}\n\n"
            "Check the Maya Script Editor for the complete traceback."
        ).format(exc)


        # Explicitly report when the local movie was created but
        # the subsequent review copy failed.
        if (
            local_movie
            and os.path.isfile(local_movie)
            and not review_movie
        ):
            message += (
                "\n\nThe local MOV remains available at:\n"
                + local_movie
            )


        show_error(message)


    finally:
        if sequence_dir and os.path.isdir(sequence_dir):
            try:
                shutil.rmtree(sequence_dir)
            except Exception as exc:
                info(
                    "Temporary frame cleanup failed: {}".format(exc)
                )


# ================================================================
# MAIN SHELF COMMAND
# ================================================================

def command():
    """Shelf-button entry point, matching the MayaStudioSetup structure."""
    run_forreview()


# Execute when this script is run from the Maya Shelf.



# Execute the tool when run from Maya Script Editor or Shelf.

