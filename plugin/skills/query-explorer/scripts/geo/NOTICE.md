# Sources and licences of the data in this folder

## us_places.csv.gz

- Place names, counties and coordinates: the free US Cities database v1.4 by SimpleMaps,
  https://simplemaps.com/data/us-cities, licensed under Creative Commons Attribution 4.0
  (https://creativecommons.org/licenses/by/4.0/). Changes: most columns dropped, populations replaced with
  Census estimates where the Census has one, metro areas added, one row per county added.
- Populations and metro areas: US Census Bureau (public domain).

`build_reference.py` makes this file.

## us_states.json

Made by `build_states.py` from us-atlas (https://github.com/topojson/us-atlas), itself built from US Census
Bureau boundary files, under this licence:

Copyright 2013-2019 Michael Bostock

Permission to use, copy, modify, and/or distribute this software for any purpose
with or without fee is hereby granted, provided that the above copyright notice
and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS
OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF
THIS SOFTWARE.
