"""Isolated comparison on session-separated, locally captured demonstrations."""

from pathlib import Path
import sys
import time
import cv2
import numpy as np


def compare(path):
    import torch
    from torch import nn
    from torchvision.models import mobilenet_v3_small
    from temporal import features

    torch.set_num_threads(3)
    torch.manual_seed(8)
    with np.load(path, allow_pickle=False) as data:
        images = data["images"]
        labels = data["actions"]
        sessions = data["sessions"]
    keys, y = np.unique(labels, return_inverse=True)
    windows = np.lib.stride_tricks.sliding_window_view(np.arange(len(y)), 5)
    windows = windows[sessions[windows[:, 0]] == sessions[windows[:, -1]]]
    train = sessions[windows[:, -1]] < sessions.max()
    if not train.any() or not (~train).any():
        raise ValueError("Need separate sessions")
    target = torch.from_numpy(y[windows[:, -1]]).long()
    print(len(keys), "actions", train.sum(), "train", (~train).sum(), "validation")
    for mobile in (False, True):
        backbone = None
        if mobile:
            backbone = mobilenet_v3_small(weights=None)
            backbone.classifier = nn.Identity()
            # Train the visual encoder on action labels from training sessions only.
            encoder = nn.Sequential(backbone, nn.Linear(576, len(keys)))
            opt = torch.optim.AdamW(encoder.parameters(), lr=0.002)
            pixels = (
                torch.tensor(images[:, :, :, ::-1].copy()).permute(0, 3, 1, 2).float()
                / 127.5
                - 1
            )
            ids = torch.tensor(np.flatnonzero(sessions < sessions.max()))
            for epoch in range(5):
                for batch in ids[torch.randperm(len(ids))].split(32):
                    if len(batch) < 2:
                        continue
                    loss = nn.functional.cross_entropy(
                        encoder(pixels[batch]), torch.tensor(y[batch.numpy()])
                    )
                    opt.zero_grad()
                    loss.backward()
                    opt.step()
            backbone.eval()
            with torch.no_grad():
                x = torch.cat([backbone(batch) for batch in pixels.split(32)])
        else:
            x = (
                torch.tensor(np.array([features(frame) for frame in images])).float()
                / 255
            )
        gru = nn.GRU(x.shape[-1], 32, batch_first=True)
        head = nn.Linear(32, len(keys))
        opt = torch.optim.AdamW([*gru.parameters(), *head.parameters()], lr=0.004)

        def predict(seq):
            return head(gru(seq)[0][:, -1])

        sequences = x[windows]
        ids = torch.tensor(np.flatnonzero(train))
        for epoch in range(18):
            for batch in ids[torch.randperm(len(ids))].split(64):
                loss = nn.functional.cross_entropy(
                    predict(sequences[batch]), target[batch]
                )
                opt.zero_grad()
                loss.backward()
                opt.step()
        with torch.no_grad():
            acc = (
                (predict(sequences[~train]).argmax(1) == target[~train]).float().mean()
            )
            times = []
            for i in range(110):
                t = time.monotonic()
                last = (
                    backbone(pixels[i : i + 1])
                    if mobile
                    else torch.from_numpy(features(images[i])).float()[None] / 255
                )
                predict(torch.cat([sequences[i, :4], last])[None])
                times.append((time.monotonic() - t) * 1000)
            print(
                "MobileNetV3-Small" if mobile else "Compact",
                "GRU accuracy",
                round(acc.item(), 3),
                "ms p50/95/99",
                np.percentile(times[10:], [50, 95, 99]),
            )


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
