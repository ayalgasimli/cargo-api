import pyaudio

p = pyaudio.PyAudio()

print("Available INPUT devices (microphones):")
print("-" * 40)

for i in range(p.get_device_count()):
    info = p.get_device_info_by_index(i)
    if info['maxInputChannels'] > 0:
        print(f"  Device {i}: {info['name']}")
        print(f"    Channels: {info['maxInputChannels']}")
        print(f"    Sample Rate: {info['defaultSampleRate']}")
        print()

default = p.get_default_input_device_info()
print(f"Default input device: {default['name']}")

p.terminate()
