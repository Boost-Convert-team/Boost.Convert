from collections.abc import Callable

from PIL import Image

from Blueprints.services.convertions_services.images.image_loading import MAX_IMAGE_PIXELS, load_pixels


ANIMATION_TOO_LARGE_MESSAGE = (
    "A animação tem quadros demais para esta conversão. Reduza a duração ou o tamanho e envie novamente."
)


def is_animated(image: Image.Image) -> bool:
    return image.format in {"PNG", "WEBP"} and getattr(image, "n_frames", 1) > 1


def save_animation(
    image: Image.Image,
    output_path,
    transform_frame: Callable[[Image.Image], Image.Image],
    **save_options: object,
) -> None:
    if image.width * image.height * image.n_frames > MAX_IMAGE_PIXELS:
        raise ValueError(ANIMATION_TOO_LARGE_MESSAGE)

    frames = []
    durations = []

    for index in range(image.n_frames):
        image.seek(index)
        load_pixels(image)
        frames.append(transform_frame(image))
        durations.append(image.info.get("duration", 0))

    frames[0].save(
        output_path,
        image.format,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=image.info.get("loop", 0),
        **save_options,
    )
