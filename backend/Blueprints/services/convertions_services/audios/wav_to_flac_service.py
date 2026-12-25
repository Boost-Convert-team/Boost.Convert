from Blueprints.services.convertions_services.audios.audio_conversion import convert_to_flac


def convert_wav_flac(input_path, output_path, options=None):
    convert_to_flac(input_path, output_path)
