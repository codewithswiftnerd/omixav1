# Omixa Academy

## Who does what

**Omixa staff** (admin, then **Academy**):
- add categories;
- make someone an instructor (they must have signed in once);
- publish courses, send them back with a note, or archive them;
- enrol someone free (scholarships, partners, or making up for a problem);
- see learners, completions and course sales.

**Instructors** (/academy/teach):
- build a course: title, summary, description, category, level, price, and whether it's free for Pro members;
- add sections and lessons. A lesson can be:
  - a video (YouTube or Vimeo link, played through YouTube's privacy mode or Vimeo's player);
  - reading (text);
  - a download (a file up to 25 MB);
  - a quiz (2 to 6 answers per question, a pass mark, and an explanation shown when the learner gets it right);
  - an assignment (text and/or a file, marked by the instructor);
- send the course for review;
- mark assignments;
- see their learners.

**Learners** (/academy):
- browse courses without signing in, and open the free-preview lessons;
- enrol free, buy through Paystack, or get the course free if it's included with their Pro plan;
- work through the lessons, take quizzes and hand in assignments;
- get a certificate when every lesson is done, every quiz passed and every assignment approved. The certificate is a PDF, and anyone can check it at /academy/certificate/<number>.

## Rules the server enforces

- Quiz answers are never sent to learners. Quizzes are marked on the server, a learner gets up to 10 attempts, and an answer is only revealed once it's right.
- Draft courses are hidden. Lessons stay locked until a person enrols, except free-preview lessons.
- An instructor can only edit their own courses.
- A payment must match the course price exactly and is only counted once (the same rules as Research payments).
- Videos only play from YouTube (privacy mode) and Vimeo. The page's security rules block every other video site.

## Not decided or not built yet

- **Instructor payouts:** course sales are recorded per course, but paying instructors (revenue share, when, how) is a business decision still to make.
- **Uploading videos to Omixa:** videos are linked from YouTube or Vimeo rather than stored, which keeps storage free.
- **Course reviews and ratings.**

## Storage

Downloads and assignment files use the same lasting storage as Research: Google Drive once it's connected. See `docs/RESEARCH.md`.

## Tests

`tests/test_academy.py`
