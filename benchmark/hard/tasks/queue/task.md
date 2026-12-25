The job queue below misbehaves in production. Three reports came in:

- "After a job failed for the first time, it takes twice as long as documented until it runs again."
- "Sometimes a worker gets nothing although there is work it could do."
- "Two workers both reported that they had finished the same job, and both got True."

There are more deviations from the rules in the docstring than these three reports show. Find and fix all of them. Keep the public interface and the docstring.
