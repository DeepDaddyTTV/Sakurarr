---
---
<div class="intro">
<div>
<h1>Manga in bloom.</h1>
<p>Sakurarr watches manga and manhwa sites and saves new chapters as CBZ files. It runs in Docker, and works like Sonarr v5.</p>
<div class="row"><a class="btn p" href="install.html">Install Sakurarr</a><a class="btn" href="add-a-series.html">Add a series</a></div>
</div>
{% include shot.html name="library" alt="The Series page, with ten covers. A colored bar under each one shows its state." %}
</div>
{% for group in site.data.nav %}
<h2>{{ group.group }}</h2>
<div class="cards">
{%- for item in group.pages %}{% unless item.id == "index" %}
<a href="{{ item.id }}.html">{% include icon.html name=item.icon %}<strong>{{ item.title }}</strong><span>{{ item.text }}</span></a>
{%- endunless %}{% endfor %}
</div>
{% endfor %}
<h2>Before you start</h2>
<p>Use Sakurarr only for content you are allowed to keep. It reads public pages and does not get around sign-ins, paywalls or copy protection. It downloads one chapter at a time from each site and waits between requests.</p>
<h2>Support</h2>
<p>If Sakurarr has been useful, you can support the project here:</p>
<p>{% include coffee.html %}</p>
