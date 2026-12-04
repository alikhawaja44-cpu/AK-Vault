from playwright.sync_api import sync_playwright
errs=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome')
    pg=b.new_page(viewport={'width':390,'height':844})
    pg.on('pageerror',lambda e:errs.append(str(e))); pg.on('console',lambda m:m.type=='error' and errs.append(m.text)); pg.on('dialog',lambda d:d.accept())
    pg.goto('http://localhost:5199/'); pg.wait_for_timeout(1200)
    for k in '1234': pg.click(f'.pad button:text-is("{k}")')
    pg.wait_for_timeout(800)
    pg.click('button[aria-label="Insights"], button:has-text("Insights")'); pg.wait_for_timeout(600)
    rows=pg.locator('h3:has-text("Profiles") + .card .item')
    print('profiles:', [r.replace('\n',' ') for r in rows.all_inner_texts()])
    rows.first.click(); pg.wait_for_timeout(300)
    pg.fill('.sheet input','family'); pg.click('.sheet button:text-is("Save")'); pg.wait_for_timeout(700)
    print('after:', [r.replace('\n',' ') for r in pg.locator('h3:has-text("Profiles") + .card .item').all_inner_texts()])
    b.close()
print('ERRORS:',errs[:5])
