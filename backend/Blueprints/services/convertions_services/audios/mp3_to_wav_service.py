from Blueprints.services.convertions_services.audios.audio_conversion import convert_to_wav


def convert_mp3_wav(input_path, output_path, options=None):
    convert_to_wav(input_path, output_path, options)
