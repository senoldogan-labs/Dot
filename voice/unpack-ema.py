"""The weights of EMA Lightning as they were published for PyTorch, in the one file the phone reads.
usage: python3 -I unpack-ema.py <folder with ema.pt and decoder.pt> <new file>"""
import json, math, pickle, sys, zipfile
from array import array
from collections import OrderedDict


class Weights(pickle.Unpickler):
    """Knows numbers and what holds them, and nothing else that a pickle could bring along."""

    def __init__(self, path):
        self.file = zipfile.ZipFile(path)
        self.index = next(name for name in self.file.namelist() if name.endswith("/data.pkl"))
        super().__init__(self.file.open(self.index))

    def find_class(self, module, name):
        known = {"collections.OrderedDict": OrderedDict, "torch.FloatStorage": None, "torch._utils._rebuild_tensor_v2": self.tensor}
        return known[f"{module}.{name}"]

    def persistent_load(self, storage):
        return array("f", self.file.read(self.index.replace("data.pkl", f"data/{storage[2]}")))

    @staticmethod
    def tensor(storage, start, shape, *_):
        return shape, storage[start:start + math.prod(shape)]


def folded(length, direction):
    """Convolutions were taught as a direction and a length for every row."""
    (rows, *_), numbers = direction
    size = len(numbers) // rows
    whole = array("f")
    for row, wanted in enumerate(length[1]):
        part = numbers[row * size:(row + 1) * size]
        scale = wanted / math.sqrt(sum(number * number for number in part))
        whole.extend(number * scale for number in part)
    return direction[0], whole


published, new = sys.argv[1:]
tensors = dict(Weights(f"{published}/ema.pt").load()["ema"])
decoder = Weights(f"{published}/decoder.pt").load()["G"]
for name, tensor in decoder.items():
    if name.endswith("weight_g"):
        tensors["decoder." + name[:-2]] = folded(tensor, decoder[name[:-1] + "v"])
    elif not name.endswith("weight_v"):
        tensors["decoder." + name] = tensor
index, end = {}, 0
for name, (shape, numbers) in tensors.items():
    index[name] = {"dtype": "F32", "shape": shape, "data_offsets": [end, end + 4 * len(numbers)]}
    end += 4 * len(numbers)
head = json.dumps(index).encode()
head += b" " * (-len(head) % 8)
with open(new, "wb") as file:
    file.write(len(head).to_bytes(8, "little") + head)
    for _, numbers in tensors.values():
        numbers.tofile(file)
