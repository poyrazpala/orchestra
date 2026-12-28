The text buffer below misbehaves. Short tests look fine, but after many changes users see wrong letters, wrong counts and positions, now and then an exception, and some calls that should be refused are accepted.

The docstring describes the right behaviour. Find and fix all mistakes. There are many of them, in all parts of the file, and no list of them exists. Keep the public interface, the docstring and the way in which the text is stored: every call must stay fast for texts that are far too long for the memory.
