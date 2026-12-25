from Blueprints.services.convertions_services.audios.audio_conversion import convert_to_mp3


def convert_flac_mp3(input_path, output_path, options=None):
    convert_to_mp3(input_path, output_path, options)
