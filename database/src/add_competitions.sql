CREATE TABLE IF NOT EXISTS `competitions` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `name` VARCHAR(100) NOT NULL,
  `competition_date` DATE NOT NULL,
  `is_active` TINYINT(1) NOT NULL DEFAULT 0,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS `competition_categories` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `competition_id` INT NOT NULL,
  `name` VARCHAR(100) NOT NULL,
  `min_age` SMALLINT UNSIGNED NULL,
  `max_age` SMALLINT UNSIGNED NULL,
  `weapon_id` INT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT `competition_categories_competition_FK`
    FOREIGN KEY (`competition_id`) REFERENCES `competitions` (`id`)
    ON DELETE CASCADE ON UPDATE NO ACTION,
  CONSTRAINT `competition_categories_weapon_FK`
    FOREIGN KEY (`weapon_id`) REFERENCES `weapons` (`id`)
    ON DELETE NO ACTION ON UPDATE NO ACTION
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS `competition_programs` (
  `competition_id` INT NOT NULL,
  `programm_id` INT NOT NULL,
  `status` ENUM('pending', 'included', 'exception') NOT NULL,
  `override_category_id` INT NULL,
  `score_override` SMALLINT UNSIGNED NULL,
  `added_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`competition_id`, `programm_id`),
  CONSTRAINT `competition_programs_competition_FK`
    FOREIGN KEY (`competition_id`) REFERENCES `competitions` (`id`)
    ON DELETE CASCADE ON UPDATE NO ACTION,
  CONSTRAINT `competition_programs_programm_FK`
    FOREIGN KEY (`programm_id`) REFERENCES `programm` (`id`)
    ON DELETE NO ACTION ON UPDATE NO ACTION,
  CONSTRAINT `competition_programs_category_FK`
    FOREIGN KEY (`override_category_id`)
    REFERENCES `competition_categories` (`id`)
    ON DELETE SET NULL ON UPDATE NO ACTION
) ENGINE=InnoDB;

ALTER TABLE `competition_programs`
  ADD COLUMN IF NOT EXISTS `score_override` SMALLINT UNSIGNED NULL;

CREATE TABLE IF NOT EXISTS `competition_slideshow_settings` (
  `competition_id` INT NOT NULL,
  `enabled` TINYINT(1) NOT NULL DEFAULT 0,
  `delay_seconds` SMALLINT UNSIGNED NOT NULL DEFAULT 10,
  PRIMARY KEY (`competition_id`),
  CONSTRAINT `competition_slideshow_settings_competition_FK`
    FOREIGN KEY (`competition_id`) REFERENCES `competitions` (`id`)
    ON DELETE CASCADE ON UPDATE NO ACTION
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS `competition_slideshow_slides` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `competition_id` INT NOT NULL,
  `slide_order` SMALLINT UNSIGNED NOT NULL,
  `slide_type` ENUM('leaderboard', 'image', 'text') NOT NULL,
  `category_id` INT NULL,
  `content` TEXT NULL,
  `image_path` VARCHAR(255) NULL,
  PRIMARY KEY (`id`),
  INDEX `competition_slideshow_order_idx` (`competition_id`, `slide_order`),
  CONSTRAINT `competition_slideshow_slides_competition_FK`
    FOREIGN KEY (`competition_id`) REFERENCES `competitions` (`id`)
    ON DELETE CASCADE ON UPDATE NO ACTION,
  CONSTRAINT `competition_slideshow_slides_category_FK`
    FOREIGN KEY (`category_id`) REFERENCES `competition_categories` (`id`)
    ON DELETE CASCADE ON UPDATE NO ACTION
) ENGINE=InnoDB;
